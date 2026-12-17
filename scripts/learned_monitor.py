"""Learned failure monitors under the within-(agent, task) protocol (pre-specified in
docs/decisions.md, 2026-12-17).

For each repeated-attempt dataset and each prefix (k = 10, 20 steps, runs still alive at step k;
and the full run), build about 60 trajectory features per run, then score every run out-of-fold
(5-fold GroupKFold by task, seed 0) with four monitors:
  M1  gradient boosting, agent-blind features;
  M2  M1 plus agent identity (categorical);
  M3  pairwise logistic regression trained on (failed, solved) pairs inside (agent, task) groups
      of the training tasks, i.e. trained for exactly the within-group discrimination;
  M4  gradient boosting on features centred within the run's (agent, task) group: a label-free
      reference from parallel attempts of the same agent on the same task.
AUROC for failure is reported pooled, same task, same agent and same (agent, task), per dataset
and pooled over datasets with a 2000-draw (dataset, task) cluster bootstrap.

Usage: uv run python scripts/learned_monitor.py data results
"""
import json
import os
import sys
import zlib

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

sys.path.insert(0, os.path.dirname(__file__))
from reference_signal import group_stats  # noqa: E402

TAGS = ["rebench", "rebench_ml", "cli", "cli_ml", "tb2", "tb2h", "oh"]
PREFIXES = [10, 20, None]  # None = full run
KINDS = ["search", "run", "view", "edit", "other", "none", "submit", "wait"]
FLAGS = ["w_format_error", "w_exact_repeat", "w_repeated_error", "w_redundant_view", "w_timeout", "w_output_overflow", "wasted"]
N_HASH = 32
N_BOOT = 2000
MAX_PAIRS_PER_GROUP = 25
STEP_COLS = ["trajectory_id", "step", "n_steps", "kind", "cmd", "returncode", "obs_chars", "thought_chars", "prompt_chars"] + FLAGS


def head_bucket(cmd):
    h = cmd.fillna("").str.strip().str.split(n=1).str[0].fillna("")
    u = pd.Series(h.unique())
    codes = {x: zlib.crc32(x.encode()) % N_HASH for x in u}
    return h.map(codes).astype(np.int16)


def load(data, tag):
    runs = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"),
                           columns=["trajectory_id", "instance_id", "agent_config_id", "resolved", "n_steps"])
    runs = runs[runs.resolved.notna()].copy()
    runs["failed"] = (~runs.resolved.astype(bool)).astype(int)
    steps = pd.read_parquet(os.path.join(data, f"{tag}_steps.parquet"), columns=STEP_COLS)
    steps = steps[steps.trajectory_id.isin(runs.trajectory_id)]
    steps["hb"] = head_bucket(steps.cmd)
    steps["err"] = (steps.returncode.notna() & (steps.returncode != 0)).astype(np.int8)
    steps["rc_nan"] = steps.returncode.isna().astype(np.int8)
    steps = steps.sort_values(["trajectory_id", "step"], kind="stable").reset_index(drop=True)
    return runs, steps


def features(s, k):
    """s: steps of the prefix (sorted by trajectory, step). Returns one row per trajectory."""
    g = s.groupby("trajectory_id", sort=True)
    n = g.size().rename("n")
    F = pd.DataFrame(index=n.index)
    kc = pd.crosstab(s.trajectory_id, s.kind).reindex(columns=KINDS, fill_value=0)
    F[[f"kind_{c}" for c in KINDS]] = kc.div(n, axis=0).values
    F["err_share"] = g.err.mean()
    F["rc_nan_share"] = g.rc_nan.mean()
    # last 5 steps of the prefix
    pos_from_end = g.cumcount(ascending=False)
    F["err_last5"] = s[pos_from_end < 5].groupby("trajectory_id").err.mean()
    # longest error streak (relative to prefix length) and current streak at the end
    blk = (s.err != s.groupby("trajectory_id").err.shift()).cumsum()
    streak = s[s.err == 1].groupby(["trajectory_id", blk[s.err == 1]]).size()
    F["max_err_streak"] = streak.groupby(level=0).max().reindex(F.index).fillna(0) / n
    F["log_obs_mean"] = np.log1p(s.obs_chars).groupby(s.trajectory_id).mean()
    F["log_obs_max"] = np.log1p(g.obs_chars.max())
    F["log_thought_mean"] = np.log1p(s.thought_chars).groupby(s.trajectory_id).mean()
    F["log_prompt_last"] = np.log1p(g.prompt_chars.last())
    F["prompt_growth"] = (np.log1p(g.prompt_chars.last()) - np.log1p(g.prompt_chars.first())) / n
    for f in FLAGS:
        F[f"share_{f}"] = s[f].astype(float).groupby(s.trajectory_id).mean()
    F["waste_last5"] = s[pos_from_end < 5].groupby("trajectory_id").wasted.mean()
    F["cmd_unique"] = g.cmd.nunique() / n
    nxt = s.groupby("trajectory_id").kind.shift(-1)
    F["edit_then_run"] = ((s.kind == "edit") & (nxt == "run")).groupby(s.trajectory_id).sum() / n
    pos = g.cumcount()
    last_edit = pos.where(s.kind == "edit").groupby(s.trajectory_id).max()
    F["since_last_edit"] = ((n - 1 - last_edit) / n).reindex(F.index).fillna(1.0)
    hb = pd.crosstab(s.trajectory_id, s.hb).reindex(columns=range(N_HASH), fill_value=0)
    F[[f"hb_{i}" for i in range(N_HASH)]] = hb.div(n, axis=0).values
    if k is None:
        F["log_n_steps"] = np.log1p(n)
    return F.fillna(0.0)


def gbm():
    return HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=31,
                                          l2_regularization=1.0, random_state=0)


def pairwise_fit(X, y, grp, rng):
    """Logistic regression on feature differences of (failed, solved) pairs within groups."""
    D = []
    for idx in pd.Series(np.arange(len(y))).groupby(grp).indices.values():
        f = idx[y[idx] == 1]
        sv = idx[y[idx] == 0]
        if len(f) == 0 or len(sv) == 0:
            continue
        pairs = [(a, b) for a in f for b in sv]
        if len(pairs) > MAX_PAIRS_PER_GROUP:
            pairs = [pairs[i] for i in rng.choice(len(pairs), MAX_PAIRS_PER_GROUP, replace=False)]
        D.extend(X[a] - X[b] for a, b in pairs)
    D = np.array(D)
    Xd = np.vstack([D, -D])
    yd = np.r_[np.ones(len(D)), np.zeros(len(D))]
    m = LogisticRegression(max_iter=2000, fit_intercept=False)
    m.fit(Xd, yd)
    return m.coef_.ravel()


def oof_scores(F, meta):
    """F: features (rows aligned with meta). Returns dict model -> out-of-fold score."""
    X = F.values.astype(float)
    y = meta.failed.values
    grp = (meta.agent_config_id + "|" + meta.instance_id).values
    Xc = (F - F.groupby(grp).transform("mean")).values  # M4: centred within (agent, task)
    agent_code = pd.factorize(meta.agent_config_id)[0]
    X2 = np.column_stack([X, agent_code])
    out = {m: np.full(len(y), np.nan) for m in ["M1", "M2", "M3", "M4"]}
    rng = np.random.default_rng(0)
    for tr, te in GroupKFold(n_splits=5).split(X, y, groups=meta.instance_id.values):
        if len(np.unique(y[tr])) < 2:
            continue
        out["M1"][te] = gbm().fit(X[tr], y[tr]).predict_proba(X[te])[:, 1]
        m2 = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=31, l2_regularization=1.0,
                                            random_state=0, categorical_features=[X2.shape[1] - 1])
        out["M2"][te] = m2.fit(X2[tr], y[tr]).predict_proba(X2[te])[:, 1]
        mu, sd = X[tr].mean(0), X[tr].std(0) + 1e-9
        w = pairwise_fit((X[tr] - mu) / sd, y[tr], grp[tr], rng)
        out["M3"][te] = ((X[te] - mu) / sd) @ w
        out["M4"][te] = gbm().fit(Xc[tr], y[tr]).predict_proba(Xc[te])[:, 1]
    return out


def auc_point(d, col, lev):
    x = d
    if lev in ("pooled", "same_task"):
        x = x.assign(agent_config_id="*")
    if lev in ("pooled", "same_agent"):
        x = x.assign(instance_id="*")
    a = group_stats(x, col)
    return a.u.sum() / a.pairs.sum() if len(a) else np.nan


def main(data, results):
    out_dir = os.path.join(results, "learned_monitor")
    os.makedirs(out_dir, exist_ok=True)
    allrows = []
    for tag in TAGS:
        runs, steps = load(data, tag)
        for k in PREFIXES:
            if k is None:
                s, meta = steps, runs
            else:
                alive = runs[runs.n_steps > k]
                s = steps[(steps.step < k) & steps.trajectory_id.isin(alive.trajectory_id)]
                meta = alive
            F = features(s, k)
            meta = meta.set_index("trajectory_id").loc[F.index].reset_index()
            sc = oof_scores(F.reset_index(drop=True), meta)
            for m, v in sc.items():
                allrows.append(meta.assign(dataset=tag, prefix="full" if k is None else str(k), model=m, score=v))
            msg = {m: round(auc_point(meta.assign(score=v), "score", "same_agent_task"), 3) for m, v in sc.items()}
            pooled = {m: round(auc_point(meta.assign(score=v), "score", "pooled"), 3) for m, v in sc.items()}
            print(f"{tag:10s} k={k} runs={len(meta)} pooled {pooled} | within (agent, task) {msg}", flush=True)
    S = pd.concat(allrows, ignore_index=True)
    S[["dataset", "prefix", "model", "trajectory_id", "agent_config_id", "instance_id", "failed", "score"]].to_parquet(
        os.path.join(out_dir, "oof_scores.parquet"))
    summarize(S, out_dir)


def summarize(S, out_dir):
    R = {}
    rng = np.random.default_rng(0)
    for (pfx, m), g in S.groupby(["prefix", "model"]):
        r = {"by_dataset": {}}
        for tag, d in g.groupby("dataset"):
            r["by_dataset"][tag] = {lev: auc_point(d, "score", lev) for lev in ["pooled", "same_task", "same_agent", "same_agent_task"]}
        # pooled over datasets: within-(agent, task) with (dataset, task) cluster bootstrap
        a = pd.concat([group_stats(d, "score").assign(ds=tag) for tag, d in g.groupby("dataset")])
        t = a.groupby(["ds", "task"])[["u", "pairs"]].sum()
        idx = rng.integers(0, len(t), (N_BOOT, len(t)))
        bs = t.u.values[idx].sum(1) / t.pairs.values[idx].sum(1)
        r["pooled_within_agent_task"] = dict(auroc=float(t.u.sum() / t.pairs.sum()),
                                             ci95=[float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))],
                                             groups=int(len(a)))
        R[f"{m}|k={pfx}"] = r
        pw = r["pooled_within_agent_task"]
        print(f"{m} k={pfx}: within (agent, task) pooled {pw['auroc']:.3f} [{pw['ci95'][0]:.3f}, {pw['ci95'][1]:.3f}] | "
              + " ".join(f"{t}:{v['pooled']:.2f}/{v['same_agent_task']:.2f}" for t, v in r["by_dataset"].items()), flush=True)
    json.dump(R, open(os.path.join(out_dir, "summary.json"), "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
