"""SWE-rebench: bootstrap (over test tasks) compute saved by the waste stop rule minus a
plain step cap, at matched share of resolved runs lost and at matched pass@5 lost.

Usage: uv run python scripts/rebench_stop_bootstrap.py data results [tag]
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from analyze import split_of  # noqa: E402

M = [3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30]
CAPS = [20, 30, 40, 50, 60, 70, 80, 100, 120, 150, 200, 250]
T_RUNS = [0.01, 0.02, 0.03, 0.05]
T_P5 = [0.005, 0.01, 0.02]


def main(data, out, tag="rebench"):
    runs = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"))
    runs = runs[(runs.n_steps > 0) & (runs.instance_id.map(split_of) == "test")].copy()
    runs["resolved"] = runs.resolved.astype(bool)
    runs["grp"] = runs.agent_config_id + "|" + runs.instance_id
    st = pd.read_parquet(os.path.join(data, f"{tag}_steps.parquet"), columns=["trajectory_id", "step", "weight", "wasted"])
    st = st[st.trajectory_id.isin(runs.trajectory_id)].sort_values(["trajectory_id", "step"])
    g = st.groupby("trajectory_id")
    st["cum_w"] = g.weight.cumsum()
    st["cum_waste"] = g.wasted.cumsum()
    t = runs.set_index("trajectory_id")[["instance_id", "grp", "resolved"]].copy()
    t["tot"] = g.weight.sum()
    for m in M:
        f = st[st.cum_waste >= m].groupby("trajectory_id").head(1).set_index("trajectory_id")
        t[f"m{m}"] = (t.tot - f.cum_w).reindex(t.index).fillna(0).clip(lower=0)
        t[f"m{m}_fired"] = t.index.isin(f.index)
    for L in CAPS:
        f = st[st.step == L].set_index("trajectory_id")
        t[f"c{L}"] = (t.tot - f.cum_w + f.weight).reindex(t.index).fillna(0)
        t[f"c{L}_fired"] = t.index.isin(f.index)
    t = t.reset_index()

    def curves(tt):
        res = tt.resolved.sum()
        solved = tt[tt.resolved].grp.unique()
        out = {}
        for name, keys in [("waste", [f"m{m}" for m in M]), ("cap", [f"c{L}" for L in CAPS])]:
            pts = []
            for k in keys:
                fired = tt[f"{k}_fired"]
                lost_runs = (tt.resolved & fired).sum() / res
                still = set(tt[tt.resolved & ~fired].grp)
                lost_p5 = 1 - len(still & set(solved)) / max(len(solved), 1)
                pts.append((lost_runs, lost_p5, tt[k].sum() / tt.tot.sum()))
            out[name] = np.array(pts)
        return out

    def diffs(tt):
        c = curves(tt)
        vals = []
        for q in T_RUNS:
            vals.append(np.interp(q, *zip(*sorted(zip(c["waste"][:, 0], c["waste"][:, 2])))) -
                        np.interp(q, *zip(*sorted(zip(c["cap"][:, 0], c["cap"][:, 2])))))
        for q in T_P5:
            vals.append(np.interp(q, *zip(*sorted(zip(c["waste"][:, 1], c["waste"][:, 2])))) -
                        np.interp(q, *zip(*sorted(zip(c["cap"][:, 1], c["cap"][:, 2])))))
        return vals

    point = diffs(t)
    rng = np.random.default_rng(0)
    tasks = t.instance_id.unique()
    idx = {k: v.index.values for k, v in t.groupby("instance_id")}
    boots = []
    for b in range(500):
        samp = rng.choice(tasks, len(tasks), replace=True)
        tb = t.loc[np.concatenate([idx[s] for s in samp])].copy()
        # keep duplicated tasks distinct for pass@5 groups
        tb["grp"] = tb.grp + "#" + np.repeat(np.arange(len(samp)), [len(idx[s]) for s in samp]).astype(str)
        boots.append(diffs(tb))
    boots = np.array(boots)
    labels = [f"resolved_runs_lost={q}" for q in T_RUNS] + [f"pass@5_lost={q}" for q in T_P5]
    res = {lab: dict(saved_diff_pp=100 * float(point[i]),
                     ci95_pp=[100 * float(np.percentile(boots[:, i], 2.5)), 100 * float(np.percentile(boots[:, i], 97.5))])
           for i, lab in enumerate(labels)}
    json.dump(res, open(os.path.join(out, f"{tag}_stop_bootstrap.json"), "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "rebench")
