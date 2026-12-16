"""Three analyses suggested by recent agent-trajectory work (see docs/REPORT.md, "Links to recent work").

1. Peak-context ceiling (cf. ACON, arXiv 2510.00615; ICLR-compression, arXiv 2609.29875).
   How much smaller would the context be if waste were removed? Character-based, per run:
   ctx_k = prompt characters at step k; the text step j adds to later contexts is
   added_j = max(0, ctx_{j+1} - ctx_j) (its own output and observation); a context reset
   (summary/truncation: ctx_{j+1} < 0.7 ctx_j) ends the carry. Two variants:
     mask  replace a wasted step's observation with a NOTICE_CHARS notice (what the planned
           intervention does); the call itself is still made;
     drop  remove wasted steps entirely (an oracle upper bound: the call is not made either).
   Reported: peak-context reduction (1 - max ctx' / max ctx) and total-input reduction.

2. Divergence analysis (cf. Who&When, arXiv 2505.00212: failure attribution).
   Within a (config, task) group, pair every failed attempt with every solved one. The divergence
   step d is the first step whose normalised command differs. Is the failed attempt's divergent
   step more often wasted than the solved attempt's? In practice attempts rarely share a prefix
   (63-78% differ at the first command), so two coarser anchors carry the analysis: the first edit
   (where the agent commits to a fix; waste before vs after it, failed minus solved) and the
   failed-minus-solved waste gap over relative position (deciles of the run). A cause of failure
   should show up early or before the first edit; a symptom should grow late in the run.

3. Attempt diversity vs pass@5 (cf. RAGEN-2, arXiv 2604.06268: template collapse).
   Similarity of a group's 5 attempts = mean pairwise Jaccard similarity of their sets of action
   signatures (action kind + file names it names), since exact commands almost never repeat across
   attempts (exact-command similarity is reported too).
   Does a config whose attempts are more alike solve fewer tasks at pass@5, given task difficulty?
   Group-level logit: pass@5 ~ similarity (z) + task difficulty (logit of the other configs'
   resolve rate on the task) + log mean steps + config fixed effects, SEs clustered by task.

Usage: uv run python scripts/trajectory_extras.py data results
"""
import json
import os
import sys
from itertools import combinations

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.waste import PATHLIKE_RE  # noqa: E402

NOTICE_CHARS = 150
RESET = 0.7
MULTI = ["rebench", "rebench_ml", "cli", "cli_ml", "tb2", "tb2h", "oh"]
ALL = ["swebench_verified"] + MULTI
RNG = np.random.default_rng(0)


def load(data, out, tag):
    cols = ["step", "cmd", "kind", "prompt_chars", "obs_chars", "thought_chars", "wasted"]
    if tag == "swebench_verified":
        runs = pd.read_parquet(os.path.join(data, "runs.parquet"))
        ok = pd.read_csv(os.path.join(out, "per_submission.csv"))
        runs = runs[runs.submission.isin(ok[ok.label_ok].submission)].copy()
        runs["trajectory_id"] = runs.submission + "/" + runs.instance_id
        runs["agent_config_id"] = runs.submission
        st = pd.read_parquet(os.path.join(data, "steps.parquet"), columns=["submission", "instance_id"] + cols)
        st["trajectory_id"] = st.submission + "/" + st.instance_id
        st = st[st.trajectory_id.isin(runs.trajectory_id)]
    else:
        runs = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"))
        st = pd.read_parquet(os.path.join(data, f"{tag}_steps.parquet"), columns=["trajectory_id"] + cols)
    runs["resolved"] = runs.resolved.astype(bool)
    st = st.sort_values(["trajectory_id", "step"], kind="stable")
    return runs[["trajectory_id", "agent_config_id", "instance_id", "resolved", "n_steps"]], st


def signature(kind, cmd):
    """Coarse action signature: the action kind plus the file names it names (paths, digits ignored)."""
    files = sorted({f.rsplit("/", 1)[-1] for f in PATHLIKE_RE.findall(cmd or "")})[:3]
    return f"{kind}:{','.join(files)}"


def by_run(st):
    """dict trajectory_id -> dict of numpy arrays."""
    out = {}
    tid = st.trajectory_id.values
    cuts = np.flatnonzero(tid[1:] != tid[:-1]) + 1
    starts = np.r_[0, cuts]
    ends = np.r_[cuts, len(tid)]
    cmd = st.cmd.fillna("").str.replace(r"\s+", " ", regex=True).str.strip().values
    pc, oc, tc = (st[c].values.astype(float) for c in ["prompt_chars", "obs_chars", "thought_chars"])
    w = st.wasted.values.astype(bool)
    kind = st.kind.fillna("none").values
    sig = np.array([signature(k, c) for k, c in zip(kind, cmd)], dtype=object)
    for a, b in zip(starts, ends):
        out[tid[a]] = dict(cmd=cmd[a:b], kind=kind[a:b], sig=sig[a:b], pc=pc[a:b], oc=oc[a:b], tc=tc[a:b], w=w[a:b])
    return out


# ------------------------------------------------------------------ 1. peak context
def peak_context(r):
    ctx, w, oc, tc = r["pc"], r["w"], r["oc"], r["tc"]
    n = len(ctx)
    if n == 0 or ctx.max() <= 0:
        return None
    added = np.empty(n)
    reset = np.zeros(n, bool)
    added[:-1] = np.maximum(0.0, ctx[1:] - ctx[:-1])
    reset[:-1] = ctx[1:] < RESET * ctx[:-1]
    added[-1] = tc[-1] + oc[-1]
    res = {}
    for variant in ["mask", "drop"]:
        rem = np.where(w, added if variant == "drop" else np.minimum(added, np.maximum(0.0, oc - NOTICE_CHARS)), 0.0)
        carry = np.zeros(n)
        c = 0.0
        for k in range(n):
            carry[k] = c
            c = 0.0 if reset[k] else c + rem[k]
        new = np.maximum(ctx - carry, 0.0)
        made = ~w if variant == "drop" else np.ones(n, bool)  # dropped calls are not made at all
        res[f"{variant}_peak_red"] = 1 - new[made].max() / ctx.max() if made.any() else 1.0
        res[f"{variant}_input_red"] = 1 - new[made].sum() / ctx.sum()
    return res


# ------------------------------------------------------------------ 2. divergence
def first_diff(a, b):
    m = min(len(a), len(b))
    neq = np.flatnonzero(a[:m] != b[:m])
    return int(neq[0]) if len(neq) else m


def decile_rates(w):
    n = len(w)
    if n == 0:
        return np.full(10, np.nan)
    pos = np.minimum((np.arange(n) * 10) // n, 9)
    s = np.bincount(pos, weights=w.astype(float), minlength=10)
    c = np.bincount(pos, minlength=10)
    with np.errstate(invalid="ignore"):
        return s / np.where(c == 0, np.nan, c)


def edit_split(r):
    """(waste rate before the first edit, after it, first edit's relative position, no edit at all)."""
    w = r["w"]
    n = len(w)
    e = np.flatnonzero(r["kind"] == "edit")
    if n == 0:
        return np.array([np.nan] * 4)
    if len(e) == 0:
        return np.array([w.mean(), np.nan, np.nan, 1.0])
    e = e[0]
    return np.array([w[:e].mean() if e > 0 else np.nan, w[e:].mean(), e / n, 0.0])


def divergence(runs, R):
    pairs, prof = [], []
    for (cfg, task), g in runs.groupby(["agent_config_id", "instance_id"]):
        if g.resolved.all() or (~g.resolved).all():
            continue
        fails = [t for t in g[~g.resolved].trajectory_id if t in R]
        wins = [t for t in g[g.resolved].trajectory_id if t in R]
        for f in fails:
            for s in wins:
                a, b = R[f], R[s]
                d = first_diff(a["cmd"], b["cmd"])
                nf, ns = len(a["w"]), len(b["w"])
                pairs.append(dict(
                    cfg=cfg, task=task, d=d, nf=nf, ns=ns,
                    d_rel_f=d / nf if nf else np.nan,
                    f_wasted_at_d=bool(a["w"][d]) if d < nf else np.nan,
                    s_wasted_at_d=bool(b["w"][d]) if d < ns else np.nan,
                    f_waste_before=a["w"][:d].mean() if d > 0 else np.nan,
                    s_waste_before=b["w"][:d].mean() if d > 0 else np.nan,
                    f_waste_after=a["w"][d:].mean() if d < nf else np.nan,
                    s_waste_after=b["w"][d:].mean() if d < ns else np.nan,
                    f_first_waste_before_d=bool(a["w"][:d].any()) if a["w"].any() else np.nan))
        # waste profile over relative position, failed minus solved, averaged within the group
        fd = np.nanmean([decile_rates(R[t]["w"]) for t in fails], axis=0) if fails else None
        sd = np.nanmean([decile_rates(R[t]["w"]) for t in wins], axis=0) if wins else None
        if fd is not None and sd is not None:
            fe = np.nanmean([edit_split(R[t]) for t in fails], axis=0)
            se = np.nanmean([edit_split(R[t]) for t in wins], axis=0)
            prof.append(dict(cfg=cfg, task=task, **{f"f{i}": fd[i] for i in range(10)}, **{f"s{i}": sd[i] for i in range(10)},
                             f_pre=fe[0], s_pre=se[0], f_post=fe[1], s_post=se[1], f_edit_rel=fe[2], s_edit_rel=se[2],
                             f_no_edit=fe[3], s_no_edit=se[3]))
    return pd.DataFrame(pairs), pd.DataFrame(prof)


def boot_mean(df, col, n=500):
    """Mean of col with a task-cluster bootstrap CI."""
    d = df[["task", col]].dropna()
    if d.empty:
        return dict(mean=None)
    g = d.groupby("task")[col].agg(["sum", "count"])
    s, c = g["sum"].values, g["count"].values
    idx = RNG.integers(0, len(g), size=(n, len(g)))
    bs = s[idx].sum(1) / c[idx].sum(1)
    return dict(mean=float(s.sum() / c.sum()), ci=[float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5))], n=int(c.sum()))


# ------------------------------------------------------------------ 3. diversity
def jaccard_sim(sets):
    sims = [len(a & b) / len(a | b) for a, b in combinations(sets, 2) if (a | b)]
    return float(np.mean(sims)) if sims else np.nan


def diversity(runs, R):
    rows = []
    for (cfg, task), g in runs.groupby(["agent_config_id", "instance_id"]):
        tids = [t for t in g.trajectory_id if t in R]
        if len(tids) < 2:
            continue
        sets = [set(R[t]["sig"]) for t in tids]
        cmd_sets = [set(c for c in R[t]["cmd"] if c) for t in tids]
        edit_sets = [set(sg for sg, k in zip(R[t]["sig"], R[t]["kind"]) if k == "edit") for t in tids]
        first5 = [tuple(R[t]["sig"][:5]) for t in tids]
        same5 = np.mean([a == b for a, b in combinations(first5, 2)])
        rows.append(dict(cfg=cfg, task=task, k=len(tids), sim=jaccard_sim(sets), sim_exact_cmd=jaccard_sim(cmd_sets),
                         sim_edits=jaccard_sim(edit_sets), same_first5=same5,
                         solved=int(g.resolved.sum()), n=len(g), log_steps=np.log1p(g.n_steps.mean())))
    d = pd.DataFrame(rows)
    # task difficulty from the other configs (leave this config out)
    t = d.groupby("task")[["solved", "n"]].transform("sum")
    p_other = (t.solved - d.solved + 0.5) / (t.n - d.n + 1)
    d["difficulty"] = np.log(p_other / (1 - p_other))
    d["pass5"] = (d.solved > 0).astype(int)
    return d


def trigrams(kinds):
    k = [x for x in kinds if x != "none"]
    return {tuple(k[i:i + 3]) for i in range(len(k) - 2)}


def input_dependence(runs, R, n_pairs=3000):
    """RAGEN-2-style cross-input check, per config: how much more alike are a config's attempts on
    the same task than on different tasks? Uses sets of action-kind trigrams (no file names, so
    the task's own files can't make attempts look alike). distinct = within - across."""
    from scipy.stats import spearmanr
    rows = []
    for cfg, g in runs[runs.trajectory_id.isin(R.keys())].groupby("agent_config_id"):
        tri = {t: trigrams(R[t]["kind"]) for t in g.trajectory_id}
        within = [jaccard_sim([tri[t] for t in gg.trajectory_id]) for _, gg in g.groupby("instance_id") if len(gg) > 1]
        tids, tasks = g.trajectory_id.values, g.instance_id.values
        i, j = RNG.integers(0, len(tids), n_pairs), RNG.integers(0, len(tids), n_pairs)
        keep = tasks[i] != tasks[j]
        across = [jaccard_sim([tri[tids[a]], tri[tids[b]]]) for a, b in zip(i[keep], j[keep])]
        rows.append(dict(cfg=cfg, within=np.nanmean(within), across=np.nanmean(across), resolve=g.resolved.mean()))
    d = pd.DataFrame(rows)
    d["distinct"] = d.within - d.across
    rho, p = spearmanr(d.distinct, d.resolve)
    rho_w, p_w = spearmanr(d.within, d.resolve)
    return dict(mean_within=float(d.within.mean()), mean_across=float(d.across.mean()), mean_distinct=float(d.distinct.mean()),
                spearman_distinct_vs_resolve=dict(rho=float(rho), p=float(p), n=int(len(d))),
                spearman_within_vs_resolve=dict(rho=float(rho_w), p=float(p_w)),
                per_config=d.round(4).to_dict(orient="records"))


def diversity_model(d):
    import statsmodels.formula.api as smf
    d = d.dropna(subset=["sim"]).copy()
    d["sim_z"] = (d.sim - d.sim.mean()) / d.sim.std()
    out = {}
    for name, f in [("pass5", "pass5 ~ sim_z + difficulty + log_steps + C(cfg)"),
                    ("pass5_no_length", "pass5 ~ sim_z + difficulty + C(cfg)")]:
        try:
            m = smf.logit(f, d).fit(disp=0, cov_type="cluster", cov_kwds={"groups": pd.factorize(d.task)[0]})
            out[name] = dict(or_per_sd=float(np.exp(m.params["sim_z"])), p=float(m.pvalues["sim_z"]),
                             ci=[float(np.exp(m.conf_int().loc["sim_z", 0])), float(np.exp(m.conf_int().loc["sim_z", 1]))],
                             n=int(m.nobs))
        except Exception as e:  # e.g. perfect separation in a small set
            out[name] = dict(error=str(e)[:200])
    # mean resolved count (pass@1 x 5) as a linear model, same controls
    m = smf.ols("solved ~ sim_z + difficulty + log_steps + C(cfg)", d).fit(
        cov_type="cluster", cov_kwds={"groups": pd.factorize(d.task)[0]})
    out["solved_count_ols"] = dict(coef_per_sd=float(m.params["sim_z"]), p=float(m.pvalues["sim_z"]))
    cfg = d.groupby("cfg").agg(sim=("sim", "mean"), resolve=("solved", "sum"), n=("n", "sum"))
    from scipy.stats import spearmanr
    rho, p = spearmanr(cfg.sim, cfg.resolve / cfg.n)
    out["config_level_spearman_sim_vs_resolve"] = dict(rho=float(rho), p=float(p), n=int(len(cfg)))
    # all-fail groups vs partly solved groups, matched on difficulty tercile
    d["diff_bin"] = pd.qcut(d.difficulty, 3, labels=False, duplicates="drop")
    comp = d.assign(all_fail=d.solved == 0).groupby(["diff_bin", "all_fail"]).sim.mean().unstack()
    out["sim_by_difficulty_tercile"] = {str(k): {("all_fail" if c else "some_solved"): float(v) for c, v in row.items()}
                                        for k, row in comp.iterrows()}
    out["mean_similarity"] = float(d.sim.mean())
    out["mean_similarity_exact_cmd"] = float(d.sim_exact_cmd.mean())
    out["mean_similarity_edits"] = float(d.sim_edits.mean())
    out["mean_same_first5"] = float(d.same_first5.mean())
    return out


# ------------------------------------------------------------------ main
def main(data, out):
    od = os.path.join(out, "extras")
    os.makedirs(od, exist_ok=True)
    R_all = {"peak_context": {}, "divergence": {}, "diversity": {}, "notice_chars": NOTICE_CHARS}
    peak_cfg, prof_all = [], []
    for tag in ALL:
        runs, st = load(data, out, tag)
        R = by_run(st)
        # 1. peak context
        pk = []
        for tid, cfg in zip(runs.trajectory_id, runs.agent_config_id):
            if tid in R:
                r = peak_context(R[tid])
                if r:
                    pk.append(dict(trajectory_id=tid, cfg=cfg, **r))
        pk = pd.DataFrame(pk)
        R_all["peak_context"][tag] = dict(
            runs=int(len(pk)), **{f"mean_{c}": float(pk[c].mean()) for c in pk.columns if c.endswith("_red")},
            **{f"median_{c}": float(pk[c].median()) for c in pk.columns if c.endswith("_red")},
            share_runs_mask_peak_red_ge_10pct=float((pk.mask_peak_red >= 0.10).mean()),
            share_runs_mask_peak_red_ge_25pct=float((pk.mask_peak_red >= 0.25).mean()))
        c = pk.groupby("cfg")[[x for x in pk.columns if x.endswith("_red")]].mean().reset_index()
        c.insert(0, "benchmark", tag)
        peak_cfg.append(c)
        print(tag, "peak", json.dumps({k: round(v, 4) if isinstance(v, float) else v for k, v in R_all["peak_context"][tag].items()}))
        if tag not in MULTI:
            continue
        # 2. divergence
        pairs, prof = divergence(runs, R)
        res = dict(pairs=int(len(pairs)), groups=int(pairs.groupby(["cfg", "task"]).ngroups),
                   median_divergence_step=float(pairs.d.median()),
                   median_divergence_rel=float(pairs.d_rel_f.median()),
                   share_diverge_at_step0=float((pairs.d == 0).mean()))
        for col in ["f_wasted_at_d", "s_wasted_at_d", "f_waste_before", "s_waste_before", "f_waste_after", "s_waste_after",
                    "f_first_waste_before_d"]:
            pairs[col] = pairs[col].astype(float)
            res[col] = boot_mean(pairs, col)
        pairs["gap_at_d"] = pairs.f_wasted_at_d - pairs.s_wasted_at_d
        pairs["gap_after"] = pairs.f_waste_after - pairs.s_waste_after
        res["gap_at_d"] = boot_mean(pairs, "gap_at_d")
        res["gap_after"] = boot_mean(pairs, "gap_after")
        gaps = {}
        for i in range(10):
            prof[f"g{i}"] = prof[f"f{i}"] - prof[f"s{i}"]
            gaps[i] = boot_mean(prof, f"g{i}")
        res["decile_gap_failed_minus_solved"] = gaps
        for a, b, name in [("f_pre", "s_pre", "gap_before_first_edit"), ("f_post", "s_post", "gap_after_first_edit"),
                           ("f_edit_rel", "s_edit_rel", "gap_first_edit_position"), ("f_no_edit", "s_no_edit", "gap_no_edit_share")]:
            prof[name] = prof[a] - prof[b]
            res[name] = boot_mean(prof, name)
            res[a] = float(prof[a].mean())
            res[b] = float(prof[b].mean())
        res["decile_failed"] = [float(prof[f"f{i}"].mean()) for i in range(10)]
        res["decile_solved"] = [float(prof[f"s{i}"].mean()) for i in range(10)]
        R_all["divergence"][tag] = res
        prof["benchmark"] = tag
        prof_all.append(prof)
        print(tag, "div", res["pairs"], "d_med", res["median_divergence_step"], "at_d f/s",
              round(res["f_wasted_at_d"]["mean"], 3), round(res["s_wasted_at_d"]["mean"], 3),
              "after f/s", round(res["f_waste_after"]["mean"], 3), round(res["s_waste_after"]["mean"], 3),
              "gaps", [round(gaps[i]["mean"], 3) for i in range(10)])
        # 3. diversity
        dv = diversity(runs, R)
        if dv.cfg.nunique() < 2:  # task difficulty comes from the other configs: not available with one model
            R_all["diversity"][tag] = dict(note="one config: no difficulty control, descriptive only",
                                           mean_similarity=float(dv.sim.mean()), mean_same_first5=float(dv.same_first5.mean()))
        else:
            R_all["diversity"][tag] = diversity_model(dv)
        R_all["diversity"][tag]["input_dependence"] = input_dependence(runs, R)
        print(tag, "div5", json.dumps(R_all["diversity"][tag])[:400])
    pd.concat(peak_cfg).to_csv(os.path.join(od, "peak_context_per_config.csv"), index=False, float_format="%.4f")
    json.dump(R_all, open(os.path.join(od, "trajectory_extras.json"), "w"), indent=1)
    figure(R_all, od)


def figure(R, od):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(6.5, 3.8))
    names = dict(rebench="SWE-rebench", rebench_ml="SWE-rebench ML", cli="CLIs", cli_ml="CLIs ML",
                 tb2="TB2 Terminus-2", tb2h="TB2 harnesses", oh="OpenHands corpus")
    x = (np.arange(10) + 0.5) * 10
    for tag, d in R["divergence"].items():
        dg = d["decile_gap_failed_minus_solved"]
        g = [dg.get(i, dg.get(str(i)))["mean"] * 100 for i in range(10)]  # int keys in memory, str after JSON
        ax.plot(x, g, "-o", ms=3, label=names[tag])
    ax.axhline(0, color="black", lw=0.8)
    ax.set_xlabel("Position in the run (% of its steps)")
    ax.set_ylabel("Waste rate, failed minus solved (points)")
    ax.set_title("Waste gap between failed and solved attempts (same config, same task)", fontsize=10)
    ax.legend(frameon=False, fontsize=7, ncol=2)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(od, "fig_waste_gap_by_position.png"), dpi=200)


if __name__ == "__main__":
    main(*sys.argv[1:3])
