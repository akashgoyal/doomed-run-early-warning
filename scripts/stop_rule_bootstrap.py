"""Bootstrap (over test tasks) the compute saved by the waste stop rule minus a plain step cap,
compared at the same share of resolved runs lost (linear interpolation along each curve).

Usage: uv run python scripts/stop_rule_bootstrap.py data results
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from analyze import STOP_CAPS, STOP_M, matched_saving, split_of  # noqa: E402

M = STOP_M
CAPS = STOP_CAPS
TARGETS = [0.01, 0.02, 0.03, 0.05]


def per_run_tables(steps):
    """For each run: total weight, resolved; for each rule: saved weight if it fires (else 0)."""
    g = steps.groupby(["submission", "instance_id"])
    steps = steps.assign(cum_w=g.weight.cumsum(), cum_waste=g.wasted.cumsum())
    tot = g.weight.sum().rename("tot")
    out = pd.DataFrame(tot)
    for m in M:
        first = steps[steps.cum_waste >= m].groupby(["submission", "instance_id"]).head(1).set_index(["submission", "instance_id"])
        out[f"m{m}"] = (out.tot - first.cum_w).reindex(out.index).fillna(0.0).clip(lower=0)
    for L in CAPS:
        first = steps[steps.step == L].set_index(["submission", "instance_id"])
        out[f"c{L}"] = (out.tot - first.cum_w + first.weight).reindex(out.index).fillna(0.0)
    return out


def curve(t, keys):
    res = t.resolved.sum()
    pts = []
    for k in keys:
        fired = t[k] > 0
        pts.append(((t.resolved & fired).sum() / res, t[k].sum() / t.tot.sum()))
    pts = sorted(pts)
    return np.array([p[0] for p in pts]), np.array([p[1] for p in pts])


def at(x, y, target):
    return matched_saving(x, y, target)


def main(data, out):
    runs = pd.read_parquet(os.path.join(data, "runs.parquet"))
    ok = pd.read_csv(os.path.join(out, "per_submission.csv"), index_col=0)
    runs = runs[runs.submission.isin(ok.index[ok.label_ok]) & runs.resolved.notna() & (runs.n_steps > 0)]
    runs = runs[runs.instance_id.map(split_of) == "test"]
    steps = pd.read_parquet(os.path.join(data, "steps.parquet"), columns=["submission", "instance_id", "step", "weight", "wasted"])
    steps = steps.merge(runs[["submission", "instance_id"]], on=["submission", "instance_id"]).sort_values(["submission", "instance_id", "step"])
    t = per_run_tables(steps).join(runs.set_index(["submission", "instance_id"]).resolved.astype(bool))
    t = t.reset_index()
    mk, ck = [f"m{m}" for m in M], [f"c{L}" for L in CAPS]

    def diff(tt):
        xm, ym = curve(tt, mk)
        xc, yc = curve(tt, ck)
        return [at(xm, ym, q) - at(xc, yc, q) for q in TARGETS]

    point = diff(t)
    rng = np.random.default_rng(0)
    tasks = t.instance_id.unique()
    idx = {k: v.index.values for k, v in t.groupby("instance_id")}
    boots = []
    for _ in range(500):
        samp = rng.choice(tasks, len(tasks), replace=True)
        boots.append(diff(t.loc[np.concatenate([idx[s] for s in samp])]))
    boots = np.array(boots)
    res = {f"resolved_lost={q}": dict(saved_diff_pp=100 * point[i],
                                      ci95_pp=[100 * float(np.nanpercentile(boots[:, i], 2.5)), 100 * float(np.nanpercentile(boots[:, i], 97.5))],
                                      replicates_reaching_target=int(np.isfinite(boots[:, i]).sum()))
           for i, q in enumerate(TARGETS)}
    json.dump(res, open(os.path.join(out, "stop_rule_bootstrap.json"), "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
