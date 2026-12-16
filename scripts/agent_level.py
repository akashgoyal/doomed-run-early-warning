"""Is waste an agent-level signal? Three checks on the multi-config datasets.

1. Variance decomposition of the run-level waste rate (and of resolved, for comparison): share of
   variance explained by config alone, task alone, config + task (additive), and config x task cell
   means (multi-attempt data only; the rest is attempt-to-attempt noise).
2. Split-half reliability: split tasks in half at random, compute each config's waste rate and
   resolve rate on each half, and correlate the halves across configs (Spearman).
3. Small-budget ranking: sample k tasks, one attempt per config and task (the same tasks for every
   config). Rank configs by waste rate (low = good) or by resolve rate on the sample, and correlate
   with each config's resolve rate on the held-out tasks (all attempts). This asks whether a few
   tasks' worth of waste ranks agents as well as a few tasks' worth of pass/fail.
4. Difficulty invariance: split tasks into an easy and a hard half by their mean resolve rate over
   all configs, and correlate each config's waste rate (and resolve rate) on the two halves.
5. The decomposition of check 1 repeated for the direct wasted-token share
   (`data/wasted_tokens_runs.parquet`), the unit used by arXiv 2611.07238.

Seeds fixed (0). Usage: uv run python scripts/agent_level.py data results
"""
import json
import warnings
import os
import sys

import numpy as np
import pandas as pd
from scipy.stats import spearmanr

warnings.filterwarnings("ignore", message="An input array is constant")

DATASETS = [("swebench_verified", "runs", "SWE-bench Verified"), ("rebench", "rebench", "SWE-rebench"),
            ("rebench_ml", "rebench_ml", "SWE-rebench multilingual"), ("cli", "cli", "Vendor CLIs"),
            ("tb2", "tb2", "TB2 Terminus-2"), ("tb2h", "tb2h", "TB2 harnesses")]
KS = [3, 5, 10, 20, 40]
N_REP = 300


def load(data, results, tag):
    if tag == "runs":
        r = pd.read_parquet(os.path.join(data, "runs.parquet"))
        ok = pd.read_csv(os.path.join(results, "per_submission.csv"))
        r = r[r.submission.isin(ok[ok.label_ok].submission)]
        r = r.rename(columns=dict(submission="agent_config_id"))
    else:
        r = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"))
    tok = pd.read_parquet(os.path.join(data, "wasted_tokens_runs.parquet"), columns=["agent_config_id", "trajectory_id", "share_direct"])
    tid = "trajectory_id" if "trajectory_id" in r else "instance_id"
    r = r.merge(tok.rename(columns=dict(trajectory_id=tid)), on=["agent_config_id", tid], how="left") if tid == "trajectory_id" else r.assign(share_direct=np.nan)
    r = r[["agent_config_id", "instance_id", "resolved", "n_wasted", "n_steps", "share_direct"]].copy()
    r = r[r.resolved.notna()].copy()  # 24 SWE-bench Verified runs have no label, as in analyze.py
    r["resolved"] = r.resolved.astype(float)
    r["waste_rate"] = r.n_wasted / r.n_steps.clip(lower=1)
    # keep tasks every config attempted, so configs are compared on the same tasks
    n_cfg = r.agent_config_id.nunique()
    full = r.groupby("instance_id").agent_config_id.nunique()
    r = r[r.instance_id.isin(full[full == n_cfg].index)]
    return r.reset_index(drop=True)


def r2_of_means(y, keys):
    m = y.groupby(keys).transform("mean")
    return float(1 - ((y - m) ** 2).sum() / ((y - y.mean()) ** 2).sum())


def r2_additive(df, col):
    # two-way additive fit by alternating projections (balanced or not)
    y = df[col] - df[col].mean()
    a = pd.Series(0.0, index=df.index)
    b = pd.Series(0.0, index=df.index)
    for _ in range(50):
        a = (y - b).groupby(df.agent_config_id).transform("mean")
        b = (y - a).groupby(df.instance_id).transform("mean")
    return float(1 - ((y - a - b) ** 2).sum() / (y ** 2).sum())


def decomposition(r):
    out = {}
    multi = r.groupby(["agent_config_id", "instance_id"]).size().max() > 1
    cols = ["waste_rate", "resolved"] + (["share_direct"] if r.share_direct.notna().mean() > 0.95 else [])
    for col in cols:
        rr = r.dropna(subset=[col])
        d = dict(config=r2_of_means(rr[col], rr.agent_config_id), task=r2_of_means(rr[col], rr.instance_id),
                 config_plus_task=r2_additive(rr, col))
        if multi:
            d["config_x_task_cells"] = r2_of_means(rr[col], [rr.agent_config_id, rr.instance_id])
        out[col] = d
    return out


def split_half(r, rng):
    tasks = r.instance_id.unique()
    res = {"waste_rate": [], "resolved": []}
    for _ in range(N_REP):
        h = set(rng.choice(tasks, len(tasks) // 2, replace=False))
        a = r[r.instance_id.isin(h)].groupby("agent_config_id")[["waste_rate", "resolved"]].mean()
        b = r[~r.instance_id.isin(h)].groupby("agent_config_id")[["waste_rate", "resolved"]].mean()
        for c in res:
            res[c].append(spearmanr(a[c], b.loc[a.index, c]).statistic)
    return {c: dict(mean=float(np.mean(v)), ci95=[float(np.percentile(v, 2.5)), float(np.percentile(v, 97.5))])
            for c, v in res.items()}


def small_budget(r, rng):
    tasks = r.instance_id.unique()
    # one attempt per (config, task): index rows by cell for fast sampling
    cells = {k: g.index.values for k, g in r.groupby(["agent_config_id", "instance_id"])}
    cfgs = sorted(r.agent_config_id.unique())
    out = {}
    for k in KS:
        if k > len(tasks) // 2:
            continue
        rho = {"waste": [], "resolve": [], "waste_rank_plus_resolve_rank": []}
        for _ in range(N_REP):
            s = rng.choice(tasks, k, replace=False)
            idx = [rng.choice(cells[(c, t)]) for c in cfgs for t in s]
            samp = r.loc[idx].groupby("agent_config_id")[["waste_rate", "resolved"]].mean().loc[cfgs]
            held = r[~r.instance_id.isin(s)].groupby("agent_config_id").resolved.mean().loc[cfgs]
            w = -samp.waste_rate
            rho["waste"].append(spearmanr(w, held).statistic)
            rho["resolve"].append(spearmanr(samp.resolved, held).statistic)
            rho["waste_rank_plus_resolve_rank"].append(spearmanr(w.rank() + samp.resolved.rank(), held).statistic)
        out[k] = {m: dict(mean=float(np.nanmean(v)), ci95=[float(np.nanpercentile(v, 2.5)), float(np.nanpercentile(v, 97.5))],
                          nan_share=float(np.mean(np.isnan(v)))) for m, v in rho.items()}
        # paired: how often waste ranks at least as well as resolve
        dw = np.array(rho["waste"]) - np.array(rho["resolve"])
        out[k]["waste_minus_resolve"] = dict(mean=float(np.nanmean(dw)),
                                             ci95=[float(np.nanpercentile(dw, 2.5)), float(np.nanpercentile(dw, 97.5))],
                                             share_waste_better=float(np.nanmean(dw > 0)))
    return out


def difficulty_invariance(r):
    ease = r.groupby("instance_id").resolved.mean().sort_values(kind="stable")
    hard = set(ease.index[: len(ease) // 2])
    a = r[r.instance_id.isin(hard)].groupby("agent_config_id")[["waste_rate", "resolved"]].mean()
    b = r[~r.instance_id.isin(hard)].groupby("agent_config_id")[["waste_rate", "resolved"]].mean().loc[a.index]
    return dict(hard_half_resolve=float(a.resolved.mean()), easy_half_resolve=float(b.resolved.mean()),
                hard_half_waste=float(a.waste_rate.mean()), easy_half_waste=float(b.waste_rate.mean()),
                spearman_waste_easy_vs_hard=float(spearmanr(a.waste_rate, b.waste_rate).statistic),
                spearman_resolve_easy_vs_hard=float(spearmanr(a.resolved, b.resolved).statistic))


def main(data, results):
    R = {}
    for tag, src, label in DATASETS:
        rng = np.random.default_rng(0)
        r = load(data, results, src)
        full_rho = spearmanr(-r.groupby("agent_config_id").waste_rate.mean(),
                             r.groupby("agent_config_id").resolved.mean())
        R[tag] = dict(label=label, configs=int(r.agent_config_id.nunique()), tasks=int(r.instance_id.nunique()),
                      runs=len(r), full_data_spearman_low_waste_vs_resolve=dict(rho=float(full_rho.statistic), p=float(full_rho.pvalue)),
                      decomposition=decomposition(r), difficulty_invariance=difficulty_invariance(r), split_half=split_half(r, rng), small_budget=small_budget(r, rng))
        d = R[tag]["decomposition"]
        print(label, R[tag]["configs"], "cfgs", R[tag]["tasks"], "tasks |",
              "waste R2 cfg/task/add/cells", {k: round(v, 3) for k, v in d["waste_rate"].items()},
              "| resolved", {k: round(v, 3) for k, v in d["resolved"].items()})
        if "share_direct" in d:
            print("   wasted-token share R2", {k: round(v, 3) for k, v in d["share_direct"].items()})
        print("   easy/hard", {k: round(v, 3) for k, v in R[tag]["difficulty_invariance"].items()})
        print("   split-half", {c: round(v["mean"], 3) for c, v in R[tag]["split_half"].items()})
        for k, v in R[tag]["small_budget"].items():
            print(f"   k={k}", {m: round(x["mean"], 3) for m, x in v.items() if m != "waste_minus_resolve"},
                  "diff", round(v["waste_minus_resolve"]["mean"], 3), v["waste_minus_resolve"]["ci95"])
    os.makedirs(os.path.join(results, "agent_level"), exist_ok=True)
    with open(os.path.join(results, "agent_level", "agent_level.json"), "w") as f:
        json.dump(R, f, indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
