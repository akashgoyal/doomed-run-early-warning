"""Score the LLM-judge failure monitor (pre-specified in docs/decisions.md, 2026-12-17, N2).

Primary: within-pair AUROC over the 150 (agent, task) pairs (failed vs solved run of the same
agent on the same task): share of pairs where the failed run gets the higher P(fail), ties 1/2,
with a 2000-draw bootstrap over pairs. Secondary: AUROC on the 150 uniformly drawn runs (pooled).
For comparison on the same runs: the learned monitor M1 at k = 20 (out-of-fold scores from
learned_monitor.py) and the v2 waste rate of the first 20 steps.

Usage: uv run python scripts/score_llm_judge.py data results
"""
import glob
import json
import os
import sys

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

N_BOOT = 2000


def pair_auc(df, col):
    p = df.pivot(index="pair", columns="failed", values=col).dropna()
    d = np.sign(p[1] - p[0]).values  # +1 if the failed run scores higher
    w = (d + 1) / 2
    rng = np.random.default_rng(0)
    bs = w[rng.integers(0, len(w), (N_BOOT, len(w)))].mean(1)
    return dict(auroc=float(w.mean()), ci95=[float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], pairs=int(len(w)))


def pooled_auc(df, col):
    d = df.dropna(subset=[col])
    rng = np.random.default_rng(0)
    bs = []
    for _ in range(N_BOOT):
        s = d.iloc[rng.integers(0, len(d), len(d))]
        if s.failed.nunique() == 2:
            bs.append(roc_auc_score(s.failed, s[col]))
    return dict(auroc=float(roc_auc_score(d.failed, d[col])), ci95=[float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], n=int(len(d)))


def main(data, results):
    base = os.path.join(results, "llm_judge")
    key = pd.DataFrame(json.load(open(os.path.join(base, "key.json")))["items"])
    lab = pd.concat([pd.read_json(f, lines=True) for f in sorted(glob.glob(os.path.join(base, "labels", "chunk_*.jsonl")))])
    lab = lab.drop_duplicates("id", keep="last")
    df = key.merge(lab[["id", "p_fail"]], on="id", how="left")
    missing = int(df.p_fail.isna().sum())
    # comparison signals on the same runs
    oof = pd.read_parquet(os.path.join(results, "learned_monitor", "oof_scores.parquet"))
    m1 = oof[(oof.dataset == "rebench") & (oof.prefix == "20") & (oof.model == "M1")][["trajectory_id", "score"]]
    df = df.merge(m1.rename(columns=dict(score="m1_k20")), on="trajectory_id", how="left")
    st = pd.read_parquet(os.path.join(data, "rebench_steps.parquet"), columns=["trajectory_id", "step", "wasted"])
    w20 = st[st.step < 20].groupby("trajectory_id").wasted.mean().rename("waste_k20")
    df = df.merge(w20, on="trajectory_id", how="left")
    pairs, uni = df[df.role == "pair"], df[df.role == "uniform"]
    R = {"missing_labels": missing, "n_labelled": int(df.p_fail.notna().sum())}
    for col in ["p_fail", "m1_k20", "waste_k20"]:
        R[col] = dict(within_pair=pair_auc(pairs, col), pooled_uniform=pooled_auc(uni, col))
        print(f"{col:10s} within-pair {R[col]['within_pair']['auroc']:.3f} {np.round(R[col]['within_pair']['ci95'], 3)} "
              f"| pooled (uniform) {R[col]['pooled_uniform']['auroc']:.3f} {np.round(R[col]['pooled_uniform']['ci95'], 3)}")
    R["p_fail_distribution"] = df.p_fail.describe().to_dict()
    R["judge_vs_m1_spearman_uniform"] = float(uni[["p_fail", "m1_k20"]].corr("spearman").iloc[0, 1])
    print("missing", missing, "| p_fail", {k: round(v, 1) for k, v in R["p_fail_distribution"].items()})
    json.dump(R, open(os.path.join(base, "scores.json"), "w"), indent=1)
    df.to_csv(os.path.join(base, "scored_runs.csv"), index=False)


if __name__ == "__main__":
    main(*sys.argv[1:3])
