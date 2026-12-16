"""Sensitivity of the same-task results to which waste types count, using the label audit:
- all:          every detector (as in the main analysis)
- no_overflow:  drop output_overflow (0/20 precision in the label audit)
- validated:    only types with >=0.95 reviewed precision (format_error, exact_repeat, redundant_view, timeout)
- per_file:     all, with redundant_view replaced by its per-file-reset variant (data/{tag}_pf.parquet,
                built by scripts/build_redundancy_pf.py)
- per_file_validated: validated, with the per-file redundancy variant

Writes results/waste_sensitivity.json.
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from analyze import same_task_auroc  # noqa: E402
from download import EXTRA  # noqa: E402

RNG = np.random.default_rng(0)
TYPES = ["format_error", "exact_repeat", "repeated_error", "redundant_view", "timeout", "output_overflow"]
VARIANTS = {
    "all": TYPES,
    "no_overflow": [t for t in TYPES if t != "output_overflow"],
    "validated": ["format_error", "exact_repeat", "redundant_view", "timeout"],
    "per_file": ["format_error", "exact_repeat", "repeated_error", "redundant_view_pf", "timeout", "output_overflow"],
    "per_file_validated": ["format_error", "exact_repeat", "redundant_view_pf", "timeout"],
}


def group_aucs(df, col, group):
    """Per-group AUROC and number of (failed, resolved) pairs; groups with one outcome are skipped."""
    from sklearn.metrics import roc_auc_score
    rows = []
    for _, g in df.groupby(group):
        y = g.failed.values
        if y.min() == y.max():
            continue
        rows.append((roc_auc_score(y, g[col].values), int(y.sum() * (len(y) - y.sum()))))
    return np.array(rows)


def boot(df, col, group, n=1000):
    """Cluster bootstrap over groups. Resampling whole groups leaves each group's AUROC unchanged,
    so the bootstrap reweights per-group AUROCs (equivalent to analyze.boot_ci, much faster).
    Groups with a single outcome are drawn too, contributing nothing, as in the slow version."""
    a = group_aucs(df, col, group)
    n_groups = df[group].nunique()
    vals = []
    for _ in range(n):
        idx = RNG.integers(0, n_groups, size=n_groups)
        idx = idx[idx < len(a)]  # draws landing on single-outcome groups add no pairs
        w = a[idx, 1]
        vals.append((a[idx, 0] * w).sum() / w.sum())
    return [round(float(np.percentile(vals, 2.5)), 3), round(float(np.percentile(vals, 97.5)), 3)]


def add_pf(steps, pf_file, keys):
    pf = pd.read_parquet(pf_file).assign(w_redundant_view_pf=True)
    steps = steps.merge(pf, on=keys + ["step"], how="left")
    steps["w_redundant_view_pf"] = steps.w_redundant_view_pf.fillna(False).astype(bool)
    return steps


def add_variant_counts(runs, steps, keys):
    """A step counts as wasted under a variant if any of the variant's detectors flags it."""
    for v, types in VARIANTS.items():
        steps[f"v_{v}"] = steps[[f"w_{t}" for t in types]].any(axis=1)
    agg = steps.groupby(keys)[[f"v_{v}" for v in VARIANTS]].sum().reset_index()
    return runs.merge(agg, on=keys, how="left").fillna({f"v_{v}": 0 for v in VARIANTS})


def score(df, group):
    out = {}
    for v in VARIANTS:
        df[f"rate_{v}"] = df[f"v_{v}"] / df.n_steps
        a, pairs = same_task_auroc(df, f"rate_{v}", group=group)
        out[v] = dict(auroc=round(a, 3), ci=boot(df, f"rate_{v}", group), pairs=pairs,
                      step_rate=round(float(df[f"v_{v}"].sum() / df.n_steps.sum()), 4))
    return out


def main():
    R = {}
    runs = pd.read_parquet("data/runs.parquet")
    keep = pd.read_csv("results/per_submission.csv").query("label_ok").submission
    lab = runs[runs.resolved.notna() & (runs.n_steps > 0) & ~runs.submission.isin(EXTRA) & runs.submission.isin(keep)].copy()
    lab["failed"] = (~lab.resolved.astype(bool)).astype(int)
    st = pd.read_parquet("data/steps.parquet", columns=["submission", "instance_id", "step"] + [f"w_{t}" for t in TYPES])
    st = add_pf(st, "data/swebench_pf.parquet", ["submission", "instance_id"])
    lab = add_variant_counts(lab, st, ["submission", "instance_id"])
    assert (lab.v_all == lab.n_wasted).all()
    lab = lab.reset_index(drop=True)
    R["swebench_same_task"] = score(lab, "instance_id")
    for tag, f in [("rebench_py", "data/rebench_runs.parquet"), ("rebench_ml", "data/rebench_ml_runs.parquet"),
                   ("cli_py", "data/cli_runs.parquet"), ("cli_ml", "data/cli_ml_runs.parquet"),
                   ("tb2", "data/tb2_runs.parquet"), ("tb2h", "data/tb2h_runs.parquet")]:
        r = pd.read_parquet(f)
        r = r[r.resolved.notna() & (r.n_steps > 0)].copy()
        r["failed"] = (~r.resolved.astype(bool)).astype(int)
        r["grp"] = r.agent_config_id + "|" + r.instance_id
        st = pd.read_parquet(f.replace("runs", "steps"), columns=["trajectory_id", "step"] + [f"w_{t}" for t in TYPES])
        st = add_pf(st, f.replace("_runs", "_pf"), ["trajectory_id"])
        r = add_variant_counts(r, st, ["trajectory_id"])
        assert (r.v_all == r.n_wasted).all()
        r = r.reset_index(drop=True)
        R[f"{tag}_same_task_same_model"] = score(r, "grp")
    json.dump(R, open("results/waste_sensitivity.json", "w"), indent=1)
    print(json.dumps(R, indent=1))


if __name__ == "__main__":
    main()
