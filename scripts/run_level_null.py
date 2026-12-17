"""How precise is the run-level null? Pooled and per-agent within-(agent, task) AUROC of waste.

For each repeated-attempt dataset, the waste-rate AUROC for failure within (config, task) groups
(Mann-Whitney, ties 1/2, as in reference_signal.group_stats). Then:
- **pooled:** all groups of all datasets together, with a 2000-draw bootstrap over (dataset, task)
  clusters (seed 0). The upper 95% bound is the largest within-group AUROC the data allow.
- **per agent:** the AUROC for each config with at least 20 mixed groups, and a test against 0.5
  (cluster bootstrap over tasks). If waste carried run-level signal for some agents only, those
  agents would show up here. We count how many reach p < 0.05 against the 5% expected by chance,
  in either direction.
Run for v1 waste, v2-final waste, a run-length baseline, the v2 wasted-step count, and the v2
rate with run length partialled out.

Usage: uv run python scripts/run_level_null.py data results
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from reference_signal import group_stats  # noqa: E402

TAGS = ["rebench", "rebench_ml", "cli", "cli_ml", "tb2", "tb2h", "oh"]
N_BOOT = 2000


def load(data, tag):
    r = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"))
    r = r.merge(pd.read_parquet(os.path.join(data, f"{tag}_v2.parquet")), on="trajectory_id", how="left")
    r = r[r.resolved.notna()].copy()
    r["failed"] = (~r.resolved.astype(bool)).astype(int)
    s = r.n_steps.clip(lower=1)
    r["waste_v1"] = r.n_wasted / s
    r["waste_v2"] = r.n_wasted2_final / s
    r["log_steps"] = np.log1p(r.n_steps)
    r["count_v2"] = np.log1p(r.n_wasted2_final)
    # waste rate with run length partialled out (dataset-level linear fit on log steps)
    b = np.polyfit(r.log_steps, r.waste_v2, 1)
    r["waste_v2_resid_len"] = r.waste_v2 - np.polyval(b, r.log_steps)
    return r


def auc_boot(t, rng):
    """t: per-cluster sums (u, pairs). Point estimate and 95% bootstrap interval."""
    point = t.u.sum() / t.pairs.sum()
    idx = rng.integers(0, len(t), (N_BOOT, len(t)))
    bs = t.u.values[idx].sum(1) / t.pairs.values[idx].sum(1)
    return point, bs


def main(data, results):
    out = {}
    frames = {tag: load(data, tag) for tag in TAGS}
    for col in ["waste_v1", "waste_v2", "log_steps", "count_v2", "waste_v2_resid_len"]:
        res = {"by_dataset": {}, "per_agent": {}}
        allc = []
        for tag, r in frames.items():
            g = group_stats(r, col)
            g["config"] = [k.split("|")[0] for k in g.index]
            t = g.groupby("task")[["u", "pairs"]].sum()
            p, bs = auc_boot(t, np.random.default_rng(0))
            res["by_dataset"][tag] = dict(auroc=float(p), ci95=[float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], groups=len(g))
            allc.append(t.assign(ds=tag))
            # per agent
            pa = {}
            for cfg, gc in g.groupby("config"):
                if len(gc) < 20:
                    continue
                tc = gc.groupby("task")[["u", "pairs"]].sum()
                pc, bc = auc_boot(tc, np.random.default_rng(0))
                pval = float(2 * min((bc <= 0.5).mean(), (bc >= 0.5).mean()))
                pa[cfg] = dict(auroc=float(pc), p=min(pval, 1.0), groups=len(gc))
            res["per_agent"][tag] = pa
        T = pd.concat(allc)
        p, bs = auc_boot(T, np.random.default_rng(0))
        res["pooled"] = dict(auroc=float(p), ci95=[float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))],
                             clusters=len(T), pairs=int(T.pairs.sum()))
        agents = [v for d in res["per_agent"].values() for v in d.values()]
        res["per_agent_summary"] = dict(agents=len(agents), p_below_05=sum(a["p"] < 0.05 for a in agents),
                                        above_half_p05=sum(a["p"] < 0.05 and a["auroc"] > 0.5 for a in agents),
                                        below_half_p05=sum(a["p"] < 0.05 and a["auroc"] < 0.5 for a in agents),
                                        auroc_range=[min(a["auroc"] for a in agents), max(a["auroc"] for a in agents)],
                                        auroc_median=float(np.median([a["auroc"] for a in agents])))
        out[col] = res
        print(col, "pooled", round(p, 3), [round(x, 3) for x in res["pooled"]["ci95"]], "|", json.dumps(res["per_agent_summary"]))
        for tag, v in res["by_dataset"].items():
            print("   ", tag, round(v["auroc"], 3), [round(x, 3) for x in v["ci95"]])
    os.makedirs(os.path.join(results, "agent_level"), exist_ok=True)
    json.dump(out, open(os.path.join(results, "agent_level", "run_level_null.json"), "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
