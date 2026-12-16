"""Where does the waste stop rule's gain come from: between tasks or within a task?

On held-out test tasks, at a matched share of resolved runs lost, compare compute saved by:
- waste:       stop a run after its m-th wasted step (the rule in the report);
- waste_perm:  the same stop points, shuffled among the 5 attempts of each (config, task) group.
               It keeps everything the rule knows about the group (how much it tends to waste,
               when) and destroys any within-group link between this run's waste and its outcome;
- cap:         a plain step cap (the report's baseline);
- skip_task:   don't run at all (save the whole run) for the (config, task) pairs predicted to fail
               before execution, from the task's resolve rate under the *other* configs and the
               config's resolve rate on dev tasks (logistic fit on dev tasks). Deployable on a
               leaderboard-style setup where other models have tried the task;
- skip_oracle: skip using the failure rate of the run's own siblings (leave-one-out). Not
               deployable: a strong reference for pure between-task allocation.

Decomposition at each loss level: waste - cap = (waste_perm - cap) + (waste - waste_perm),
i.e. a between-task part plus a within-task part. CIs: 500 task-bootstrap replicates, each with
a fresh permutation. Point estimates for waste_perm average 50 permutations.

Usage: uv run python scripts/stop_decomposition.py data results [tags...]
"""
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from analyze import STOP_CAPS, STOP_M, matched_saving, split_of  # noqa: E402

M = STOP_M
CAPS = STOP_CAPS
Q = [0.01, 0.02, 0.03, 0.05, 0.10]
N_PERM, N_BOOT, SEED = 50, 500, 0


def logit(p):
    return np.log(p / (1 - p))


def fit_logistic(X, y, iters=50):
    X = np.column_stack([np.ones(len(X)), X])
    w = np.zeros(X.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-X @ w))
        H = X.T @ (X * (p * (1 - p))[:, None]) + 1e-6 * np.eye(len(w))
        w += np.linalg.solve(H, X.T @ (y - p))
    return w


def task_scores(runs):
    """Pre-execution failure score per run: other configs' rate on the task + own config's dev rate."""
    dev = runs[runs.split == "dev"]
    cfg_dev = dev.groupby("agent_config_id").resolved.agg(["sum", "count"])
    cfg_rate = (cfg_dev["sum"] + 0.5) / (cfg_dev["count"] + 1)
    tc = runs.groupby(["instance_id", "agent_config_id"]).resolved.agg(["sum", "count"])
    ti = runs.groupby("instance_id").resolved.agg(["sum", "count"])
    key = pd.MultiIndex.from_arrays([runs.instance_id, runs.agent_config_id])
    s_other = ti.loc[runs.instance_id, "sum"].values - tc.loc[key, "sum"].values
    n_other = ti.loc[runs.instance_id, "count"].values - tc.loc[key, "count"].values
    x1 = logit((s_other + 0.5) / (n_other + 1))
    x2 = logit(cfg_rate.reindex(runs.agent_config_id).fillna(0.5).values)
    X = np.column_stack([x1, x2])
    d = (runs.split == "dev").values
    w = fit_logistic(X[d], runs.resolved.values[d].astype(float))
    p_res = 1 / (1 + np.exp(-(w[0] + X @ w[1:])))
    return 1 - p_res, w


def prepare(data, tag):
    runs = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"))
    runs = runs[runs.n_steps > 0].copy()
    runs["resolved"] = runs.resolved.astype(bool)
    runs["split"] = runs.instance_id.map(split_of)
    runs["skip_task"], w = task_scores(runs)
    runs = runs[runs.split == "test"].copy()
    runs["grp"] = runs.agent_config_id + "|" + runs.instance_id
    g = runs.groupby("grp").resolved
    n, s = g.transform("count"), g.transform("sum")
    runs["skip_oracle"] = np.where(n > 1, (n - 1 - (s - runs.resolved)) / (n - 1).clip(lower=1), 0.5)

    st = pd.read_parquet(os.path.join(data, f"{tag}_steps.parquet"),
                         columns=["trajectory_id", "step", "weight", "wasted"])
    st = st[st.trajectory_id.isin(runs.trajectory_id)].sort_values(["trajectory_id", "step"])
    order = {t: i for i, t in enumerate(runs.trajectory_id)}
    st["ri"] = st.trajectory_id.map(order)
    st = st.sort_values(["ri", "step"])
    gs = st.groupby("ri")
    st["pos"] = gs.cumcount()
    st["cum_w"] = gs.weight.cumsum()
    st["cum_waste"] = gs.wasted.cumsum()
    nsteps = gs.size().reindex(range(len(runs))).fillna(0).astype(int).values
    tot = gs.weight.sum().reindex(range(len(runs))).fillna(0).values
    offs = np.concatenate([[0], np.cumsum(nsteps)[:-1]])
    cumw = st.cum_w.values
    # stop position for the waste rule (first step at which cum_waste >= m), -1 if never
    stop = np.full((len(M), len(runs)), -1)
    for j, m in enumerate(M):
        f = st[st.cum_waste >= m].groupby("ri").head(1)
        stop[j, f.ri.values] = f.pos.values
    # step-cap savings (as in rebench_stop_bootstrap.py: stop before step L runs)
    cap_saved = np.zeros((len(CAPS), len(runs)))
    cap_fired = np.zeros((len(CAPS), len(runs)), bool)
    for j, L in enumerate(CAPS):
        f = st[st.step == L]
        cap_saved[j, f.ri.values] = tot[f.ri.values] - f.cum_w.values + f.weight.values
        cap_fired[j, f.ri.values] = True
    return dict(runs=runs.reset_index(drop=True), nsteps=nsteps, tot=tot, offs=offs, cumw=cumw,
                stop=stop, cap_saved=cap_saved, cap_fired=cap_fired, w=w)


def waste_saved(D, stop):
    """Savings and fired flags when run i stops at position stop[j, i] (-1 = never)."""
    fired = (stop >= 0) & (stop < D["nsteps"][None, :])
    idx = np.where(fired, D["offs"][None, :] + np.clip(stop, 0, None), 0)
    saved = np.where(fired, D["tot"][None, :] - D["cumw"][idx], 0.0)
    return np.clip(saved, 0, None), fired


def permute_within(grp_codes, rng):
    """Index array that shuffles runs within each group."""
    key = rng.random(len(grp_codes))
    order = np.lexsort((key, grp_codes))           # runs sorted by group, random within
    base = np.lexsort((np.arange(len(grp_codes)), grp_codes))  # runs sorted by group, stable
    perm = np.empty(len(grp_codes), int)
    perm[base] = order
    return perm


def curve_grid(saved, fired, res, tot, sel):
    r, T = res[sel], tot[sel].sum()
    lost = (fired[:, sel] & r[None, :]).sum(1) / max(r.sum(), 1)
    frac = saved[:, sel].sum(1) / T
    return lost, frac


def curve_skip(score, res, tot, sel):
    o = np.argsort(-score[sel], kind="stable")
    r, t = res[sel][o], tot[sel][o]
    lost = np.concatenate([[0], np.cumsum(r) / max(r.sum(), 1)])
    frac = np.concatenate([[0], np.cumsum(t) / t.sum()])
    return lost, frac


def at(lost, frac, q):
    return matched_saving(lost, frac, q)


def evaluate(D, sel, perm_idx_list, rng_tie):
    runs = D["runs"]
    res, tot = runs.resolved.values, D["tot"]
    out = {}
    s, f = waste_saved(D, D["stop"])
    l, fr = curve_grid(s, f, res, tot, sel)
    out["waste"] = [at(l, fr, q) for q in Q]
    l, fr = curve_grid(D["cap_saved"], D["cap_fired"], res, tot, sel)
    out["cap"] = [at(l, fr, q) for q in Q]
    vals = []
    for p in perm_idx_list:
        s, f = waste_saved(D, D["stop"][:, p])
        l, fr = curve_grid(s, f, res, tot, sel)
        vals.append([at(l, fr, q) for q in Q])
    out["waste_perm"] = list(np.mean(vals, 0))
    for name in ["skip_task", "skip_oracle"]:
        sc = runs[name].values + 1e-9 * rng_tie.random(len(runs))
        l, fr = curve_skip(sc, res, tot, sel)
        out[name] = [at(l, fr, q) for q in Q]
    return out


def run(data, out_dir, tag):
    D = prepare(data, tag)
    runs = D["runs"]
    rng = np.random.default_rng(SEED)
    codes = pd.factorize(runs.grp)[0]
    allsel = np.arange(len(runs))
    point = evaluate(D, allsel, [permute_within(codes, rng) for _ in range(N_PERM)], rng)

    tasks = runs.instance_id.unique()
    tidx = {k: v.index.values for k, v in runs.groupby("instance_id")}
    boots = {k: [] for k in point}
    for _ in range(N_BOOT):
        samp = rng.choice(tasks, len(tasks), replace=True)
        sel = np.concatenate([tidx[t] for t in samp])
        # duplicated tasks: one permutation of the original groups is enough (savings are per run)
        b = evaluate(D, sel, [permute_within(codes, rng)], rng)
        for k in b:
            boots[k].append(b[k])
    boots = {k: np.array(v) for k, v in boots.items()}

    def ci(a):
        return [round(100 * float(np.nanpercentile(a, 2.5)), 2), round(100 * float(np.nanpercentile(a, 97.5)), 2)]

    res = dict(dataset=tag, test_runs=len(runs), groups=int(runs.grp.nunique()),
               mixed_groups=int((runs.groupby("grp").resolved.nunique() > 1).sum()),
               skip_task_logit_weights=[round(float(x), 3) for x in D["w"]], levels={})
    for i, q in enumerate(Q):
        e = {k: round(100 * point[k][i], 2) for k in point}
        e["gain_vs_cap"] = round(100 * (point["waste"][i] - point["cap"][i]), 2)
        e["gain_vs_cap_ci"] = ci(boots["waste"][:, i] - boots["cap"][:, i])
        e["between_task_part"] = round(100 * (point["waste_perm"][i] - point["cap"][i]), 2)
        e["between_task_part_ci"] = ci(boots["waste_perm"][:, i] - boots["cap"][:, i])
        e["within_task_part"] = round(100 * (point["waste"][i] - point["waste_perm"][i]), 2)
        e["within_task_part_ci"] = ci(boots["waste"][:, i] - boots["waste_perm"][:, i])
        e["waste_minus_skip_task"] = round(100 * (point["waste"][i] - point["skip_task"][i]), 2)
        e["waste_minus_skip_task_ci"] = ci(boots["waste"][:, i] - boots["skip_task"][:, i])
        e["waste_minus_skip_oracle"] = round(100 * (point["waste"][i] - point["skip_oracle"][i]), 2)
        e["waste_minus_skip_oracle_ci"] = ci(boots["waste"][:, i] - boots["skip_oracle"][:, i])
        res["levels"][f"resolved_runs_lost={q}"] = e
    return res


def main(data, out_dir, tags):
    allres = {}
    for tag in tags:
        r = run(data, out_dir, tag)
        allres[tag] = r
        print(json.dumps(r, indent=1), flush=True)
    json.dump(allres, open(os.path.join(out_dir, "stop_decomposition.json"), "w"), indent=1)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3:] or ["rebench", "rebench_ml", "cli", "cli_ml"])
