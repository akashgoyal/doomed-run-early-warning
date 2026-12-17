"""Order-aware failure monitors under the within-(agent, task) protocol (pre-specified in
docs/decisions.md, 2026-12-17, "N1b").

Per prefix k (10, 20; runs still alive at step k), each run becomes an ordered k x 15 matrix of
per-step features (15 plus a first-use-of-command-head flag), and also a hashed bag of step bigrams and trigrams over (kind, error) tokens.
Monitors, scored out of fold with 5-fold GroupKFold by task (seed 0):
  S1  gradient boosting on the flattened ordered sequence
  S2  multilayer perceptron (64, 64; early stopping) on it, standardised
  S3  gradient boosting on the n-gram bag
  S4  pairwise logistic on the n-gram bag, trained on (failed, solved) pairs inside (agent, task)
      groups of training tasks

Usage: uv run python scripts/sequence_monitor.py data results
"""
import json
import os
import sys
import zlib

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold
from sklearn.neural_network import MLPClassifier

sys.path.insert(0, os.path.dirname(__file__))
import learned_monitor as L  # noqa: E402
from reference_signal import group_stats  # noqa: E402

PREFIXES = [10, 20]
N_GRAM_HASH = 256
STEP_DIM = 15


def step_vectors(steps):
    s = steps
    g = s.groupby("trajectory_id", sort=False)
    kind = pd.Categorical(s.kind, categories=L.KINDS).codes
    V = np.zeros((len(s), STEP_DIM), np.float32)
    ok = kind >= 0
    V[np.where(ok)[0], kind[ok]] = 1
    V[:, 8] = s.err.values
    V[:, 9] = s.rc_nan.values
    V[:, 10] = s.wasted.values.astype(float)
    V[:, 11] = np.log1p(s.obs_chars.values)
    V[:, 12] = np.log1p(s.thought_chars.values)
    lp = np.log1p(s.prompt_chars.astype(float))
    V[:, 13] = (lp - lp.groupby(s.trajectory_id).shift()).fillna(0).values
    rep = (s.cmd == g.cmd.shift()) & s.cmd.notna() & (s.cmd != "")
    V[:, 14] = rep.values.astype(float)
    first_head = s.groupby(["trajectory_id", "hb"]).cumcount() == 0
    return V, first_head.values.astype(np.float32)


def sequences(s, ids, k, V, first_head):
    row = pd.Series(np.arange(len(ids)), index=ids)
    r = row.loc[s.trajectory_id].values
    pos = s.step.values
    keep = pos < k
    X = np.zeros((len(ids), k, STEP_DIM + 1), np.float32)
    X[r[keep], pos[keep], :STEP_DIM] = V[keep]
    X[r[keep], pos[keep], STEP_DIM] = first_head[keep]
    return X.reshape(len(ids), -1)


def ngrams(s, ids):
    tok = s.kind.fillna("none").astype(str) + np.where(s.err.values == 1, "!", "")
    prev = tok.groupby(s.trajectory_id).shift()
    prev2 = prev.groupby(s.trajectory_id).shift()
    row = pd.Series(np.arange(len(ids)), index=ids).loc[s.trajectory_id].values
    M = np.zeros((len(ids), N_GRAM_HASH), np.float32)
    for gram in [prev + ">" + tok, prev2 + ">" + prev + ">" + tok]:
        m = gram.notna().values
        u, inv = np.unique(gram[m].values, return_inverse=True)
        b = np.array([zlib.crc32(x.encode()) % N_GRAM_HASH for x in u])[inv]
        np.add.at(M, (row[m], b), 1)
    n = pd.Series(row).value_counts().sort_index().reindex(range(len(ids)), fill_value=1).values
    return M / n[:, None]


def oof(Xs, Xn, meta):
    y = meta.failed.values
    grp = (meta.agent_config_id + "|" + meta.instance_id).values
    out = {m: np.full(len(y), np.nan) for m in ["S1", "S2", "S3", "S4"]}
    rng = np.random.default_rng(0)
    for tr, te in GroupKFold(n_splits=5).split(Xs, y, groups=meta.instance_id.values):
        out["S1"][te] = L.gbm().fit(Xs[tr], y[tr]).predict_proba(Xs[te])[:, 1]
        mu, sd = Xs[tr].mean(0), Xs[tr].std(0) + 1e-6
        mlp = MLPClassifier(hidden_layer_sizes=(64, 64), early_stopping=True, random_state=0, max_iter=200, alpha=1e-3)
        out["S2"][te] = mlp.fit((Xs[tr] - mu) / sd, y[tr]).predict_proba((Xs[te] - mu) / sd)[:, 1]
        out["S3"][te] = L.gbm().fit(Xn[tr], y[tr]).predict_proba(Xn[te])[:, 1]
        mu2, sd2 = Xn[tr].mean(0), Xn[tr].std(0) + 1e-6
        w = L.pairwise_fit((Xn[tr] - mu2) / sd2, y[tr], grp[tr], rng)
        out["S4"][te] = ((Xn[te] - mu2) / sd2) @ w
    return out


def main(data, results):
    out_dir = os.path.join(results, "learned_monitor")
    rows = []
    for tag in L.TAGS:
        runs, steps = L.load(data, tag)
        V, fh = step_vectors(steps)
        for k in PREFIXES:
            alive = runs[runs.n_steps > k].reset_index(drop=True)
            m = (steps.step.values < k) & steps.trajectory_id.isin(alive.trajectory_id).values
            s = steps[m]
            ids = alive.trajectory_id.values
            Xs = sequences(s, ids, k, V[m], fh[m])
            Xn = ngrams(s, ids)
            sc = oof(Xs, Xn, alive)
            for name, v in sc.items():
                rows.append(alive.assign(dataset=tag, prefix=k, model=name, score=v))
            pr = {n: round(L.auc_point(alive.assign(score=v), "score", "pooled"), 3) for n, v in sc.items()}
            wi = {n: round(L.auc_point(alive.assign(score=v), "score", "same_agent_task"), 3) for n, v in sc.items()}
            print(f"{tag:10s} k={k} runs={len(alive)} pooled {pr} | within {wi}", flush=True)
    S = pd.concat(rows, ignore_index=True)
    R = {}
    rng = np.random.default_rng(0)
    for (k, mname), g in S.groupby(["prefix", "model"]):
        a = pd.concat([group_stats(d, "score").assign(ds=t) for t, d in g.groupby("dataset")])
        t = a.groupby(["ds", "task"])[["u", "pairs"]].sum()
        idx = rng.integers(0, len(t), (L.N_BOOT, len(t)))
        bs = t.u.values[idx].sum(1) / t.pairs.values[idx].sum(1)
        R[f"{mname}|k={k}"] = dict(
            pooled_within_agent_task=dict(auroc=float(t.u.sum() / t.pairs.sum()),
                                          ci95=[float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))]),
            by_dataset={ds: {lev: L.auc_point(d, "score", lev) for lev in ["pooled", "same_agent_task"]} for ds, d in g.groupby("dataset")})
        p = R[f"{mname}|k={k}"]["pooled_within_agent_task"]
        print(f"{mname} k={k}: within (agent, task) pooled {p['auroc']:.3f} [{p['ci95'][0]:.3f}, {p['ci95'][1]:.3f}]", flush=True)
    json.dump(R, open(os.path.join(out_dir, "sequence_summary.json"), "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
