"""Post-hoc diagnostic (not pre-specified): where does the full-run learned-monitor signal within
(agent, task) come from?

  A  all runs, all features (the pre-specified full-run result, recomputed)
  B  all runs, end-of-run features removed (last-5 windows, steps since last edit, submit share,
     run length, final context size)
  C  normally finished runs only (exit status in reference_signal.COMPLETED), all features
  D  C with end-of-run features removed

M1 (gradient boosting, agent-blind) and M3 (within-group pairwise) only; same CV as
learned_monitor.py. Usage: uv run python scripts/learned_monitor_fullrun_diag.py data results
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
import learned_monitor as L  # noqa: E402
from reference_signal import COMPLETED, group_stats  # noqa: E402

END_FEATURES = ["err_last5", "waste_last5", "since_last_edit", "kind_submit", "log_n_steps", "log_prompt_last"]


def pooled(rows, rng):
    a = pd.concat([group_stats(d, "score").assign(ds=t) for t, d in rows])
    t = a.groupby(["ds", "task"])[["u", "pairs"]].sum()
    idx = rng.integers(0, len(t), (L.N_BOOT, len(t)))
    bs = t.u.values[idx].sum(1) / t.pairs.values[idx].sum(1)
    return dict(auroc=float(t.u.sum() / t.pairs.sum()), ci95=[float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))])


def main(data, results):
    out = {}
    rows = {(v, m): [] for v in "ABCD" for m in ["M1", "M3"]}
    for tag in L.TAGS:
        runs, steps = L.load(data, tag)
        ex = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"), columns=["trajectory_id", "exit_status"])
        runs = runs.merge(ex, on="trajectory_id", how="left")
        F = L.features(steps, None)
        meta = runs.set_index("trajectory_id").loc[F.index].reset_index()
        done = meta.exit_status.astype(str).str.lower().isin(COMPLETED).values
        out[tag] = {"completed_share": float(done.mean())}
        for v in "ABCD":
            Fv = F.drop(columns=END_FEATURES) if v in "BD" else F
            mask = done if v in "CD" else np.ones(len(meta), bool)
            if mask.sum() < 50:
                continue
            Fm, mm = Fv[mask].reset_index(drop=True), meta[mask].reset_index(drop=True)
            sc = L.oof_scores(Fm, mm)
            for m in ["M1", "M3"]:
                d = mm.assign(score=sc[m])
                rows[(v, m)].append((tag, d))
                out[tag][f"{v}_{m}"] = L.auc_point(d, "score", "same_agent_task")
        print(tag, {k: round(x, 3) for k, x in out[tag].items()}, flush=True)
    rng = np.random.default_rng(0)
    out["pooled"] = {f"{v}_{m}": pooled(r, rng) for (v, m), r in rows.items() if r}
    for k, x in out["pooled"].items():
        print(k, round(x["auroc"], 3), [round(c, 3) for c in x["ci95"]])
    json.dump(out, open(os.path.join(results, "learned_monitor", "fullrun_diag.json"), "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
