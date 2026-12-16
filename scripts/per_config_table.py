"""Per-benchmark, per-config summary: runs, resolve rate, waste, direct cost share, $ and same-task AUROC.

Usage: uv run python scripts/per_config_table.py data results/per_config_all.csv
"""
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from analyze import same_task_auroc  # noqa: E402

DATASETS = [("swebench_verified", "runs"), ("swe_rebench", "rebench"), ("swe_rebench_ml", "rebench_ml"),
            ("vendor_cli", "cli"), ("vendor_cli_ml", "cli_ml"), ("tb2_terminus", "tb2"), ("tb2_harness", "tb2h")]


def main(data, out):
    rows = []
    for name, tag in DATASETS:
        if tag == "runs":  # SWE-bench Verified: one run per task; keep submissions that passed the label check
            r = pd.read_parquet(os.path.join(data, "runs.parquet"))
            ok = pd.read_csv(os.path.join(os.path.dirname(out), "per_submission.csv"))
            r = r[r.submission.isin(ok[ok.label_ok].submission)]
            r = r.rename(columns=dict(submission="agent_config_id", model="canonical_model"))
        else:
            r = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"))
        r["failed"] = (~r.resolved.astype(bool)).astype(int)
        r["waste_rate"] = r.n_wasted / r.n_steps.clip(lower=1)
        r["grp"] = r.agent_config_id + "|" + r.instance_id
        for cfg, g in r.groupby("agent_config_id"):
            auc, pairs = same_task_auroc(g, "waste_rate", group="grp")
            rows.append(dict(benchmark=name, config=cfg, model=g.canonical_model.iloc[0], runs=len(g),
                             tasks=g.instance_id.nunique(), resolve_rate=g.resolved.mean(),
                             mean_steps=g.n_steps.mean(), waste_step_rate=g.n_wasted.sum() / g.n_steps.sum(),
                             waste_cost_direct=g.waste_cost_share_direct.mean(),
                             cost_usd=g.cost.fillna(0).sum(), auroc_same_task=auc, auroc_pairs=pairs))
    df = pd.DataFrame(rows).sort_values(["benchmark", "resolve_rate"], ascending=[True, False])
    df.to_csv(out, index=False, float_format="%.4f")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main(*sys.argv[1:3])
