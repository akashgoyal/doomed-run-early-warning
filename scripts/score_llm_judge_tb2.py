"""Score the Terminal-Bench LLM-judge replication (pre-specified in docs/decisions.md, 2026-12-17, N2b).

Primary: within-pair AUROC over the 120 (agent, task) pairs, ties 1/2, bootstrap over pairs.
Secondary: AUROC on the 120 uniformly drawn runs (pooled). Same-run comparisons: the learned
monitor M1 at k = 10 (out-of-fold, learned_monitor.py) and the v1 waste rate of the first 10 steps.

Usage: uv run python scripts/score_llm_judge_tb2.py data results
"""
import glob
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from score_llm_judge import pair_auc, pooled_auc  # noqa: E402

K = 10


def main(data, results):
    base = os.path.join(results, "llm_judge_tb2")
    key = pd.DataFrame(json.load(open(os.path.join(base, "key.json")))["items"])
    lab = pd.concat([pd.read_json(f, lines=True) for f in sorted(glob.glob(os.path.join(base, "labels", "chunk_*.jsonl")))])
    lab = lab.drop_duplicates("id", keep="last")
    df = key.merge(lab[["id", "p_fail"]], on="id", how="left")
    missing = int(df.p_fail.isna().sum())
    oof = pd.read_parquet(os.path.join(results, "learned_monitor", "oof_scores.parquet"))
    m1 = oof[oof.dataset.isin(["tb2", "tb2h"]) & (oof.prefix == str(K)) & (oof.model == "M1")][["trajectory_id", "score"]]
    df = df.merge(m1.rename(columns=dict(score="m1_k10")), on="trajectory_id", how="left")
    st = pd.concat([pd.read_parquet(os.path.join(data, f"{t}_steps.parquet"), columns=["trajectory_id", "step", "wasted"])
                    for t in ("tb2", "tb2h")])
    w = st[st.step < K].groupby("trajectory_id").wasted.mean().rename("waste_k10")
    df = df.merge(w, on="trajectory_id", how="left")
    pairs, uni = df[df.role == "pair"], df[df.role == "uniform"]
    R = {"missing_labels": missing, "n_labelled": int(df.p_fail.notna().sum())}
    for col in ["p_fail", "m1_k10", "waste_k10"]:
        R[col] = dict(within_pair=pair_auc(pairs, col), pooled_uniform=pooled_auc(uni, col))
        print(f"{col:10s} within-pair {R[col]['within_pair']['auroc']:.3f} {np.round(R[col]['within_pair']['ci95'], 3)} "
              f"| pooled (uniform) {R[col]['pooled_uniform']['auroc']:.3f} {np.round(R[col]['pooled_uniform']['ci95'], 3)}")
    for ds in ("tb2", "tb2h"):
        R[f"p_fail_within_pair_{ds}"] = pair_auc(pairs[pairs.dataset == ds], "p_fail")
        print(f"  within-pair {ds}: {R[f'p_fail_within_pair_{ds}']['auroc']:.3f} ({R[f'p_fail_within_pair_{ds}']['pairs']} pairs)")
    R["p_fail_distribution"] = df.p_fail.describe().to_dict()
    print("missing", missing, "| p_fail", {k: round(v, 1) for k, v in R["p_fail_distribution"].items()})
    json.dump(R, open(os.path.join(base, "scores.json"), "w"), indent=1)
    df.to_csv(os.path.join(base, "scored_runs.csv"), index=False)


if __name__ == "__main__":
    main(*sys.argv[1:3])
