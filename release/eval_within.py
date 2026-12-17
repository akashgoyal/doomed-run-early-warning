"""Within-(agent, task) evaluation of a run-level failure score.

Standalone: needs numpy and pandas only.

    python eval_within.py scores.csv [--labels runs_labels.parquet] [--col score] [--boot 2000]

scores.csv (or .parquet) needs columns `dataset`, `trajectory_id` and a score column, where a
higher score means "more likely to fail". The score is joined to the release labels. AUROC for
failure is reported at four levels, per dataset and pooled:

  pooled           all runs of a dataset compared with each other
  same_task        only runs of the same task
  same_agent       only runs of the same agent configuration
  same_agent_task  only parallel attempts of the same agent on the same task (the protocol)

Pooled-over-datasets intervals use a (dataset, task) cluster bootstrap. Ties count 1/2. A score
that only recognises the agent or the task scores 0.5 at the same_agent_task level.
"""
import argparse
import json

import numpy as np
import pandas as pd

LEVELS = ["pooled", "same_task", "same_agent", "same_agent_task"]


def group_u(d, col, lev):
    """Mann-Whitney U and pair count per comparison group, with the (dataset, task) cluster id."""
    agent = d.agent_config_id if lev in ("same_agent", "same_agent_task") else "*"
    task = d.instance_id if lev in ("same_task", "same_agent_task") else "*"
    key = d.dataset + "|" + agent + "|" + task
    r = d.groupby(key)[col].rank(method="average")
    g = pd.DataFrame(dict(key=key, cl=d.dataset + "|" + d.instance_id, y=d.failed, ry=r * d.failed))
    a = g.groupby("key").agg(n1=("y", "sum"), n=("y", "size"), rs=("ry", "sum"))
    a["pairs"] = a.n1 * (a.n - a.n1)
    a["u"] = a.rs - a.n1 * (a.n1 + 1) / 2
    a = a[a.pairs > 0]
    if lev in ("same_task", "same_agent_task"):
        # each group lies inside one task: cluster = (dataset, task)
        cl = g.groupby("key").cl.first().loc[a.index]
        return a.assign(cl=cl.values)
    return a.assign(cl=[k.split("|")[0] for k in a.index])


def auc(a):
    return float(a.u.sum() / a.pairs.sum()) if len(a) and a.pairs.sum() > 0 else float("nan")


def boot(a, n, rng):
    t = a.groupby("cl")[["u", "pairs"]].sum().astype(float)
    if len(t) < 2:
        return None
    idx = rng.integers(0, len(t), (n, len(t)))
    bs = t.u.values[idx].sum(1) / t.pairs.values[idx].sum(1)
    return [float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))]


def evaluate(scores, labels, col="score", n_boot=2000, seed=0):
    d = labels.merge(scores[["dataset", "trajectory_id", col]], on=["dataset", "trajectory_id"], how="inner")
    d = d.dropna(subset=[col, "resolved"]).copy()
    d["failed"] = (~d.resolved.astype(bool)).to_numpy(dtype=np.int64)
    d[col] = d[col].astype(float)
    rng = np.random.default_rng(seed)
    out = {"n_runs": int(len(d)), "per_dataset": {}, "pooled_over_datasets": {}}
    for ds, g in d.groupby("dataset"):
        out["per_dataset"][ds] = {lev: round(auc(group_u(g, col, lev)), 4) for lev in LEVELS}
    for lev in ("same_task", "same_agent_task"):
        a = group_u(d, col, lev)
        out["pooled_over_datasets"][lev] = dict(auroc=round(auc(a), 4), ci95=boot(a, n_boot, rng),
                                                pairs=int(a.pairs.sum()), groups=int(len(a)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("scores")
    ap.add_argument("--labels", default="runs_labels.parquet")
    ap.add_argument("--col", default="score")
    ap.add_argument("--boot", type=int, default=2000)
    args = ap.parse_args()
    read = pd.read_parquet if args.scores.endswith(".parquet") else pd.read_csv
    res = evaluate(read(args.scores), pd.read_parquet(args.labels), args.col, args.boot)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
