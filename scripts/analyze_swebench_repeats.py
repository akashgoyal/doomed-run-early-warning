"""Replication on SWE-bench Verified: models run 2-3 times on mini-SWE-agent (different
scaffold versions / effort settings). Group = (model family, task).

Usage: uv run python scripts/analyze_swebench_repeats.py data results

Attempts of a family are not identical configurations, so the conditional logit
(strata = family x task) includes attempt (submission) fixed effects, which absorb
systematic differences between attempts such as scaffold version or reasoning effort.
"""
import json
import os
import sys

import numpy as np
import pandas as pd
from statsmodels.discrete.conditional_models import ConditionalLogit

sys.path.insert(0, os.path.dirname(__file__))
from analyze import boot_ci, same_task_auroc  # noqa: E402

FAMILIES = {
    "claude-haiku-4.5": ["20251125_mini-v1.17.1_claude-haiku-4-5-20251001", "20260217_mini-v2.0.0_claude-4-5-haiku-high"],
    "gemini-3-flash": ["20251217_mini-v1.17.3_gemini-3-flash-preview", "20260217_mini-v2.0.0_gemini-3-flash-high"],
    "gemini-3-pro": ["20251118_mini-v1.15.0_gemini-3-pro-preview-20251118", "20260226_mini-v2.0.0_gemini-3-pro-high"],
    "gpt-5.2": ["20251211_mini-v1.17.2_gpt-5.2-2025-12-11", "20251211_mini-v1.17.2_gpt-5.2-2025-12-11-high",
                "20260217_mini-v2.0.0_gpt-5-2-high"],
    "gpt-5-mini": ["20250807_mini-v1.7.0_gpt-5-mini", "20260217_mini-v2.0.0_gpt-5-mini"],
    "claude-sonnet-4.5": ["20250929_mini-v1.13.3_sonnet-4-5-20250929", "20260217_mini-v2.0.0_claude-4-5-sonnet-high"],
    "claude-opus-4.5": ["20251124_mini-v1.16.0_claude-opus-4-5-20251101", "20260217_mini-v2.0.0_claude-4-5-opus-high"],
    "deepseek-v3.2": ["20251201_mini-v1.17.1_deepseek-v3.2-reasoner", "20260217_mini-v2.0.0_deepseek-3-2-high"],
}


def main(data, out):
    runs = pd.read_parquet(os.path.join(data, "runs.parquet"))
    fam = {s: f for f, subs in FAMILIES.items() for s in subs}
    r = runs[runs.submission.isin(fam) & runs.resolved.notna() & (runs.n_steps > 0)].copy()
    r["family"] = r.submission.map(fam)
    r["failed"] = (~r.resolved.astype(bool)).astype(int)
    r["grp"] = r.family + "|" + r.instance_id
    r["waste_rate"] = r.n_wasted / r.n_steps
    r["waste_rate_log1p"] = np.log1p(r.waste_rate * 100)
    r["log_steps"] = np.log1p(r.n_steps)
    for w in ["format_error", "exact_repeat", "repeated_error", "redundant_view", "timeout", "output_overflow"]:
        r[f"rate_{w}"] = r[f"n_{w}"] / r.n_steps
    # waste rank within its own attempt (submission): removes attempt-level shifts for the AUROC
    r["waste_pct_in_attempt"] = r.groupby("submission").waste_rate.rank(pct=True)
    mixed = r.groupby("grp").failed.transform(lambda x: x.min() != x.max())
    R = dict(dataset=dict(families=len(FAMILIES), attempts=int(r.submission.nunique()), runs=int(len(r)),
                          groups=int(r.grp.nunique()), mixed_groups=int(r[mixed].grp.nunique()),
                          resolve_rate_by_attempt=r.groupby("submission").resolved.mean().round(3).to_dict()))
    auc = {}
    for col in ["waste_rate", "waste_pct_in_attempt", "log_steps"] + [c for c in r.columns if c.startswith("rate_")]:
        auc[col] = float(same_task_auroc(r, col, group="grp")[0])
    auc["waste_pct_in_attempt_ci95"] = boot_ci(r, lambda d: same_task_auroc(d, "waste_pct_in_attempt", group="grp")[0], n=300, group="grp")
    R["same_family_same_task_auroc"] = auc
    d = r[mixed]
    # attempt dummies, dropping each family's first attempt as its reference (else collinear with strata)
    ref = {subs[0] for subs in FAMILIES.values()}
    att = pd.get_dummies(d.submission).astype(float)
    att = att[[c for c in att.columns if c not in ref]]
    cl = {}
    for feat in ["waste_rate", "waste_rate_log1p", "log_steps", "rate_format_error", "rate_exact_repeat",
                 "rate_repeated_error", "rate_redundant_view"]:
        z = (d[feat] - d[feat].mean()) / (d[feat].std() + 1e-12)
        X = pd.concat([z.rename("f"), att], axis=1)
        X = X.loc[:, X.std() > 0]
        fit = ConditionalLogit(d.failed.values, X.values, groups=d.grp.values).fit(disp=0, method="bfgs", maxiter=500)
        cl[feat] = dict(odds_ratio_per_sd=float(np.exp(fit.params[0])), p=float(fit.pvalues[0]), n=int(len(d)))
    R["clogit_family_task_strata_attempt_fe"] = cl
    json.dump(R, open(os.path.join(out, "swebench_repeats_results.json"), "w"), indent=1, default=float)
    print(json.dumps(R, indent=1, default=float))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
