"""Where does run-level signal come from? Task-agnostic waste vs task-referenced similarity.

The landscape analysis (docs/landscape_protocol.md) found that the only papers with a positive
within-agent-and-task result compare a run against other runs of the same task. This script tests
that boundary on our data. For every run in a mixed (config, task) group, using coarse action
signatures (scripts/trajectory_extras.signature):

- waste_rate: the task-agnostic baseline;
- ref_same_agent: mean Jaccard similarity to the *other* successful attempts of the same config on
  the same task, minus mean similarity to the other failed attempts (leave-one-out; needs at least
  one of each among the others);
- ref_same_agent_first{10,20}: the same, using only the first k actions of every run (deployable:
  references would be earlier attempts);
- ref_other_agents: the same, with references from *other* configs on the same task;
- ref_other_tasks (placebo): references from the same config on *other* tasks (10 successful and
  10 failed runs drawn at random, seed 0);
- log_steps: run length, for reference.

AUROC for failure within (config, task) groups (higher similarity to successes = lower failure
risk, so the similarity signals enter with a minus sign). 95% intervals from a 1000-draw task-
cluster bootstrap (seed 0).

Leave-one-out scores are biased under the null: shuffling outcomes within groups gives AUROCs of
0.44-0.49, not 0.5 (found by a permutation check; a first max-based version was worse, see
ref_score). The same-agent signals are therefore reported against a permutation null: outcomes are
shuffled within each (config, task) group 200 times (seed 0), the scores recomputed, and the
observed AUROC compared with the null mean (excess = observed - null mean; p = share of null draws
at least as large as observed). References from other configs or other tasks do not depend on the
run's own group outcomes, so their null is 0.5.

Usage: uv run python scripts/reference_signal.py data results
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from trajectory_extras import signature  # noqa: E402

DATASETS = [("rebench", "SWE-rebench"), ("rebench_ml", "SWE-rebench multilingual"), ("cli", "Vendor CLIs"),
            ("cli_ml", "Vendor CLIs multilingual"), ("tb2", "TB2 Terminus-2"), ("tb2h", "TB2 harnesses"), ("oh", "OpenHands corpus")]
SIGNALS = ["waste_rate", "ref_same_agent", "ref_same_agent_first10", "ref_same_agent_first20", "ref_other_agents",
           "ref_other_tasks", "log_steps"]
N_BOOT = 1000
N_PERM = 200
# exit statuses of runs that ended normally (others: context overflow, wall-clock limit, errors)
COMPLETED = {"completed", "submit", "submitted", "turn.completed", "success"}


def jac(a, b):
    return len(a & b) / len(a | b) if (a or b) else 0.0


def sig_sets(data, tag, keep_ids):
    st = pd.read_parquet(os.path.join(data, f"{tag}_steps.parquet"), columns=["trajectory_id", "step", "kind", "cmd"],
                         filters=[("trajectory_id", "in", list(keep_ids))])
    st = st.sort_values(["trajectory_id", "step"], kind="stable")
    st["sig"] = [signature(k, c) for k, c in zip(st.kind.fillna("none"), st.cmd.fillna("").str.replace(r"\s+", " ", regex=True))]
    full, first10, first20 = {}, {}, {}
    for tid, g in st.groupby("trajectory_id", sort=False):
        s = g.sig.tolist()
        full[tid], first10[tid], first20[tid] = set(s), set(s[:10]), set(s[:20])
    return full, first10, first20


def ref_score(sets, me, succ, fail):
    if not succ or not fail:
        return np.nan
    a = sets[me]
    # mean, not max: with leave-one-out, a failed run has one more successful reference than a
    # successful run does, and a max grows with the number of references (a max-based first
    # version was biased by construction and gave AUROCs far below 0.5)
    return float(np.mean([jac(a, sets[s]) for s in succ]) - np.mean([jac(a, sets[f]) for f in fail]))


def group_stats(d, col):
    """Per (config, task) group: Mann-Whitney U and pair count for failure vs signal (ties 1/2)."""
    d = d.dropna(subset=[col])
    key = d.agent_config_id + "|" + d.instance_id
    r = d.groupby(key)[col].rank(method="average")
    g = pd.DataFrame(dict(key=key, task=d.instance_id, y=d.failed, ry=r * d.failed))
    a = g.groupby("key").agg(task=("task", "first"), n1=("y", "sum"), n=("y", "size"), rs=("ry", "sum"))
    a["pairs"] = a.n1 * (a.n - a.n1)
    a["u"] = a.rs - a.n1 * (a.n1 + 1) / 2
    return a[a.pairs > 0]


def auc_ci(a, rng):
    if a.empty:
        return dict(auroc=None, ci95=None, pairs=0)
    t = a.groupby("task")[["u", "pairs"]].sum()
    point = t.u.sum() / t.pairs.sum()
    idx = rng.integers(0, len(t), (N_BOOT, len(t)))
    bs = t.u.values[idx].sum(1) / t.pairs.values[idx].sum(1)
    return dict(auroc=float(point), ci95=[float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], pairs=int(a.pairs.sum()))


def same_agent_perm(m, sets_by_name, rng):
    """Observed and permutation-null AUROC for the same-agent reference scores, via per-group
    similarity matrices."""
    groups = []
    for (c, t), g in m.groupby(["agent_config_id", "instance_id"]):
        tids = g.trajectory_id.tolist()
        mats = {}
        for name, sets in sets_by_name.items():
            S = np.array([[jac(sets[a], sets[b]) for b in tids] for a in tids])
            np.fill_diagonal(S, np.nan)
            mats[name] = S
        groups.append((g.failed.values.astype(float), mats))

    def auc_for(ys_list, name):
        U = P = 0.0
        for y, (y0, mats) in zip(ys_list, groups):
            S = mats[name]
            ok = ~np.isnan(S)
            succ = (y == 0)[None, :] & ok
            fail = (y == 1)[None, :] & ok
            ns, nf = succ.sum(1), fail.sum(1)
            Sz = np.nan_to_num(S)
            score = -((Sz * succ).sum(1) / np.maximum(ns, 1) - (Sz * fail).sum(1) / np.maximum(nf, 1))
            valid = (ns > 0) & (nf > 0)
            yy, sc = y[valid], score[valid]
            n1, n0 = yy.sum(), len(yy) - yy.sum()
            if n1 == 0 or n0 == 0:
                continue
            rk = pd.Series(sc).rank(method="average").values
            U += rk[yy == 1].sum() - n1 * (n1 + 1) / 2
            P += n1 * n0
        return U / P if P else np.nan

    out = {}
    real = [y for y, _ in groups]
    for name in sets_by_name:
        obs = auc_for(real, name)
        null = []
        for _ in range(N_PERM):
            null.append(auc_for([rng.permutation(y) for y in real], name))
        null = np.array(null)
        out[name] = dict(observed=float(obs), null_mean=float(null.mean()), null_95=[float(np.percentile(null, 2.5)), float(np.percentile(null, 97.5))],
                         excess=float(obs - null.mean()), p_perm=float((null >= obs).mean()))
    return out


def main(data, results):
    out = {}
    for tag, label in DATASETS:
        rng = np.random.default_rng(0)
        r = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"),
                            columns=["trajectory_id", "agent_config_id", "instance_id", "resolved", "n_steps", "n_wasted", "exit_status"])
        r["failed"] = (~r.resolved.astype(bool)).astype(int)
        r["waste_rate"] = r.n_wasted / r.n_steps.clip(lower=1)
        r["log_steps"] = np.log1p(r.n_steps)
        mix = r.groupby(["agent_config_id", "instance_id"]).failed.agg(["min", "max"])
        mixed = mix[(mix["min"] == 0) & (mix["max"] == 1)].index
        r["grp_mixed"] = pd.MultiIndex.from_frame(r[["agent_config_id", "instance_id"]]).isin(mixed)
        # runs needed: mixed-group runs plus references (other configs on the same tasks; same config on other tasks)
        mixed_tasks = set(r.loc[r.grp_mixed, "instance_id"])
        placebo = {}
        for cfg, g in r.groupby("agent_config_id"):
            s = g[g.failed == 0].trajectory_id.values
            f = g[g.failed == 1].trajectory_id.values
            placebo[cfg] = (g, s, f)
        need = set(r[r.instance_id.isin(mixed_tasks)].trajectory_id)
        for cfg, (g, s, f) in placebo.items():
            need |= set(rng.choice(s, min(len(s), 200), replace=False)) | set(rng.choice(f, min(len(f), 200), replace=False))
        full, f10, f20 = sig_sets(data, tag, need)
        print(label, "signatures for", len(full), "runs", flush=True)
        m = r[r.grp_mixed & r.trajectory_id.isin(full)].copy()
        have = r[r.trajectory_id.isin(full)]
        fail_of = dict(zip(have.trajectory_id, have.failed))
        cell = {}
        for tid, c, t in zip(have.trajectory_id, have.agent_config_id, have.instance_id):
            cell.setdefault((c, t), []).append(tid)
        task_runs = {}
        for (c, t), tids in cell.items():
            task_runs.setdefault(t, []).append((c, tids))
        pool = {}
        for cfg, (g, ps_all, pf_all) in placebo.items():
            pool[cfg] = ([x for x in ps_all if x in full], [x for x in pf_all if x in full])
        rows = []
        for tid, cfg, task in zip(m.trajectory_id, m.agent_config_id, m.instance_id):
            mine = cell[(cfg, task)]
            others = [x for x in mine if x != tid]
            succ = [x for x in others if fail_of[x] == 0]
            fail = [x for x in others if fail_of[x] == 1]
            oth = [x for c, tids in task_runs[task] if c != cfg for x in tids]
            osucc = [x for x in oth if fail_of[x] == 0]
            ofail = [x for x in oth if fail_of[x] == 1]
            mine_set = set(mine)
            ps = [x for x in pool[cfg][0] if x not in mine_set]
            pf = [x for x in pool[cfg][1] if x not in mine_set]
            ps = list(rng.choice(ps, min(10, len(ps)), replace=False)) if ps else []
            pf = list(rng.choice(pf, min(10, len(pf)), replace=False)) if pf else []
            rows.append(dict(trajectory_id=tid,
                             ref_same_agent=-ref_score(full, tid, succ, fail),
                             ref_same_agent_first10=-ref_score(f10, tid, succ, fail),
                             ref_same_agent_first20=-ref_score(f20, tid, succ, fail),
                             ref_other_agents=-ref_score(full, tid, osucc, ofail),
                             ref_other_tasks=-ref_score(full, tid, ps, pf)))
        m = m.merge(pd.DataFrame(rows), on="trajectory_id")
        res = dict(label=label, mixed_groups=int(len(mixed)), runs_scored=int(len(m)))
        for col in SIGNALS:
            res[col] = auc_ci(group_stats(m, col), np.random.default_rng(0))
        # Terminal-Bench runs can end on the harness wall-clock limit (AgentTimeoutError), which by
        # itself separates failures within groups; re-score the groups on runs that completed
        done = m[m.exit_status.fillna("completed").isin(COMPLETED)]
        res["completed_runs_only"] = dict(runs=int(len(done)), **{c: auc_ci(group_stats(done, c), np.random.default_rng(0))
                                                                for c in SIGNALS if c != "ref_same_agent_first20"})
        res["not_completed_as_signal"] = auc_ci(group_stats(m.assign(nc=(m.index.isin(done.index) == False).astype(int)), "nc"),
                                                np.random.default_rng(0))
        res["same_agent_vs_permutation_null"] = same_agent_perm(
            m, {"ref_same_agent": full, "ref_same_agent_first10": f10, "ref_same_agent_first20": f20}, np.random.default_rng(0))
        print("   permutation null:", {k: f"obs {v['observed']:.3f} null {v['null_mean']:.3f} excess {v['excess']:+.3f} p {v['p_perm']:.3f}"
                                       for k, v in res["same_agent_vs_permutation_null"].items()}, flush=True)
        out[tag] = res
        print("   completed runs only:", res["completed_runs_only"]["runs"], {c: (None if v["auroc"] is None else round(v["auroc"], 3))
              for c, v in res["completed_runs_only"].items() if c != "runs"}, "| not completed as signal:",
              res["not_completed_as_signal"]["auroc"], flush=True)
        print(label, res["mixed_groups"], "groups |", {c: (None if res[c]["auroc"] is None else
              f"{res[c]['auroc']:.3f} [{res[c]['ci95'][0]:.3f},{res[c]['ci95'][1]:.3f}]") for c in SIGNALS}, flush=True)
    os.makedirs(os.path.join(results, "agent_level"), exist_ok=True)
    json.dump(out, open(os.path.join(results, "agent_level", "reference_signal.json"), "w"), indent=1)


if __name__ == "__main__":
    main(*sys.argv[1:3])
