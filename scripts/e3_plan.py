"""E3 plan (docs/novelty_plan.md): which recorded control runs to branch, at which k, with which seeds.

Groups: (model, task) with at least one resolved and one failed control attempt in the source run
folder ("mixed"). Branch points k in {5, 20, 40} model calls, for runs that are still running at k
(more than k calls). M = 4 branches per (run, k); seed from (task, attempt, k, branch), disjoint from
the main runs' seeds (run_experiment.seed_of hashes "task:run").

Budget: at most --budget branch jobs (default 1,600). Groups are put in a random order (seed 0);
whole groups are taken in that order while they fit, so a stopped campaign leaves whole groups.
A run-time rule (outcome-blind, decided before any branch runs) can lower the budget: with
--max-days, the plan keeps only as many groups as fit, projecting each job's wall time from the
source runs (mean seconds per call x the source run's calls after k, /--concurrency).

Writes <out>/plan.jsonl (one row per job, in run order), <out>/plan_meta.json, and with --bundle a
tar of the source trajectories the plan needs (to copy to another pod by hand).

Usage: python scripts/e3_plan.py runs/exp1 runs/e3_20b [--max-days 3 --concurrency 12] [--bundle]
"""
import argparse
import hashlib
import json
import sys
import tarfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
KS, M, BUDGET = (5, 20, 40), 4, 1600


def branch_seed(task: str, run: int, k: int, b: int) -> int:
    return int(hashlib.sha256(f"e3:{task}:{run}:{k}:{b}".encode()).hexdigest(), 16) % (2**31)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("source")
    ap.add_argument("out")
    ap.add_argument("--budget", type=int, default=BUDGET)
    ap.add_argument("--max-days", type=float, default=0)
    ap.add_argument("--concurrency", type=int, default=12)
    ap.add_argument("--bundle", action="store_true")
    ap.add_argument("--ks", default="5,20,40", help="branch points (the design fixes 5,20,40; other values for tests)")
    a = ap.parse_args()
    from drw.branching import prefix_waste
    ks = tuple(int(x) for x in a.ks.split(","))
    src, out = Path(a.source), Path(a.out)
    rows = []
    for ln in (src / "results.jsonl").read_text().splitlines():
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            pass
    df = pd.DataFrame(rows).drop_duplicates(["task", "arm", "run"])
    df = df[(df.arm == "control") & ~df.error.fillna("").str.startswith(("RuntimeError", "docker", "container"))]
    g = df.groupby("task").resolved.agg(["min", "max"])
    mixed = sorted(g[(g["min"] == 0) & (g["max"] == 1)].index)
    rng = np.random.default_rng(0)
    order = list(rng.permutation(mixed))
    per_call = float((df.wall_s / df.n_calls.clip(lower=1)).mean()) if "wall_s" in df else 0.0
    jobs, groups, est_s = [], [], 0.0
    for t in order:
        gj, gs = [], 0.0
        for r in df[df.task == t].sort_values("run").itertuples():
            traj = f"trajs/{t}/control-{r.run}.traj.json"
            msgs = json.loads((src / traj).read_text())["messages"]
            for k in ks:
                if r.n_calls <= k:
                    continue
                pw = prefix_waste(msgs, k)
                for b in range(M):
                    gj.append(dict(task=t, run=int(r.run), k=k, b=b, seed=branch_seed(t, int(r.run), k, b),
                                   src_traj=traj, src_resolved=bool(r.resolved), src_n_calls=int(r.n_calls),
                                   src_exit=r.exit_status, parse_policy=getattr(r, "parse_policy", None) or "resample_then_drop", **pw))
                    gs += per_call * (r.n_calls - k)
        if len(jobs) + len(gj) > a.budget:
            break
        if a.max_days and (est_s + gs) / a.concurrency / 86400 > a.max_days:
            break
        jobs += gj
        groups.append(t)
        est_s += gs
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "plan.jsonl", "w") as f:
        for j in jobs:
            f.write(json.dumps(j) + "\n")
    meta = dict(source_dir=str(src), ks=ks, m=M, budget=a.budget, max_days=a.max_days, concurrency=a.concurrency,
                mixed_groups=len(mixed), groups_planned=len(groups), groups=groups, jobs=len(jobs),
                projected_days=round(est_s / a.concurrency / 86400, 2), source_seconds_per_call=round(per_call, 1),
                jobs_by_k={k: sum(j["k"] == k for j in jobs) for k in ks})
    (out / "plan_meta.json").write_text(json.dumps(meta, indent=1))
    print(json.dumps({k: v for k, v in meta.items() if k != "groups"}))
    if a.bundle:
        need = sorted({j["src_traj"] for j in jobs})
        with tarfile.open(out / "source_trajs.tar.gz", "w:gz") as tf:
            tf.add(src / "results.jsonl", arcname="results.jsonl")
            for p in need:
                tf.add(src / p, arcname=p)
        print(f"bundle: {out / 'source_trajs.tar.gz'} ({len(need)} trajectories + results.jsonl)")


if __name__ == "__main__":
    main()
