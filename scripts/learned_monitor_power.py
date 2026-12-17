"""Positive control for the learned-monitor null: can the same pipeline find a within-(agent, task)
signal when one exists?

At k = 20 (runs alive at step 20), shift one real feature (err_share, the share of steps with a
non-zero exit code) upward for failed runs by delta standard deviations (the feature's
within-group SD), leaving everything else untouched. That plants a run-level signal of known
size. All runs get the same N(0, SD) jitter first, so the feature's discrete grid cannot
leak which runs were shifted. We report (i) the within-(agent, task) AUROC of the shifted feature alone, and (ii) what M1
(agent-blind gradient boosting, same CV) recovers, pooled over the 7 datasets.
delta = 0 reproduces the null.

Usage: uv run python scripts/learned_monitor_power.py data results
"""
import json
import os
import sys

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold

sys.path.insert(0, os.path.dirname(__file__))
import learned_monitor as L  # noqa: E402
from reference_signal import group_stats  # noqa: E402

DELTAS = [0.0, 0.1, 0.2, 0.4]
K = 20
FEAT = "err_share"


def m1_oof(F, meta):
    X, y = F.values.astype(float), meta.failed.values
    s = np.full(len(y), np.nan)
    for tr, te in GroupKFold(n_splits=5).split(X, y, groups=meta.instance_id.values):
        s[te] = L.gbm().fit(X[tr], y[tr]).predict_proba(X[te])[:, 1]
    return s


def pooled(rows):
    a = pd.concat([group_stats(d, "score") for d in rows])
    return float(a.u.sum() / a.pairs.sum())


def main(data, results):
    base = {}
    for tag in L.TAGS:
        runs, steps = L.load(data, tag)
        alive = runs[runs.n_steps > K]
        s = steps[(steps.step < K) & steps.trajectory_id.isin(alive.trajectory_id)]
        F = L.features(s, K)
        meta = alive.set_index("trajectory_id").loc[F.index].reset_index()
        base[tag] = (F.reset_index(drop=True), meta)
    out = {}
    for d in DELTAS:
        feat_rows, mon_rows = [], []
        for tag, (F, meta) in base.items():
            grp = meta.agent_config_id + "|" + meta.instance_id
            sd = (F[FEAT] - F[FEAT].groupby(grp.values).transform("mean")).std()
            Fd = F.copy()
            # jitter every run equally so the discrete grid of err_share (multiples of 1/k) cannot
            # reveal which runs were shifted; only the planted shift differs between classes
            noise = np.random.default_rng(0).normal(0, 1, len(F))
            Fd[FEAT] = F[FEAT] + sd * noise + d * sd * meta.failed.values
            feat_rows.append(meta.assign(score=Fd[FEAT].values))
            mon_rows.append(meta.assign(score=m1_oof(Fd, meta)))
        out[d] = dict(feature_alone=pooled(feat_rows), m1_recovered=pooled(mon_rows))
        print(f"delta {d}: planted feature alone {out[d]['feature_alone']:.3f} | M1 recovers {out[d]['m1_recovered']:.3f}", flush=True)
    json.dump(out, open(os.path.join(results, "learned_monitor", "power.json"), "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
