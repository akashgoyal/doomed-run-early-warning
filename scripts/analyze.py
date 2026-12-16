"""Main analysis: wasted-effort prevalence + cost, and whether waste predicts failure.

Usage: uv run python scripts/analyze.py data results

Protocol
- Unit: one run = (model submission, SWE-bench Verified task); label = resolved.
- Tasks are split 70/30 into dev/test by a seeded hash. Anything fitted or tuned
  (classifier weights, stop-rule thresholds) uses dev tasks only; numbers marked
  "test" are on held-out tasks.
- "Same-task" AUROC: AUROC computed among runs of the same task (tasks with both
  outcomes), averaged with weights = #(resolved, failed) pairs. This equals the
  probability that, for a random resolved/failed pair *on the same task*, the
  failed run scores higher. A signal that only tracks task difficulty or model
  strength gets ~0.5 here.
"""
import hashlib
import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.waste import WASTE_ORDER  # noqa: E402

SEED = 0
RNG = np.random.default_rng(SEED)


def split_of(iid: str) -> str:
    h = int(hashlib.sha256(f"{SEED}:{iid}".encode()).hexdigest(), 16)
    return "test" if h % 10 < 3 else "dev"


STOP_M = [1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30, 40, 50, 75, 100]
STOP_CAPS = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 125, 150, 175, 200, 250, 300, 400]


def matched_saving(lost, saved, target):
    """Compute saved by a family of stop rules at a given share of resolved runs lost.

    Adds the never-stop point (0, 0), keeps the best saving reachable at or below each loss level
    (upper envelope) and interpolates linearly (a mix of two thresholds). Returns NaN when the
    curve does not reach the target, instead of extrapolating: an earlier version clamped to the
    curve's end point, which overstated savings when the coarsest rule already lost more than
    the target.
    """
    x = np.concatenate([[0.0], np.asarray(lost, float)])
    y = np.concatenate([[0.0], np.asarray(saved, float)])
    o = np.argsort(x, kind="stable")
    x, y = x[o], np.maximum.accumulate(y[o])
    if target > x.max():
        return float("nan")
    return float(np.interp(target, x, y))


def same_task_auroc(df, score_col, label_col="failed", group="instance_id"):
    num = 0.0
    den = 0
    for _, g in df.groupby(group):
        y = g[label_col].values
        if y.min() == y.max():
            continue
        pairs = int(y.sum() * (len(y) - y.sum()))
        num += roc_auc_score(y, g[score_col].values) * pairs
        den += pairs
    return num / den if den else float("nan"), den


def boot_ci(df, fn, n=500, group="instance_id"):
    """Cluster bootstrap over tasks."""
    tasks = df[group].unique()
    idx = {t: g.index.values for t, g in df.groupby(group)}
    vals = []
    for _ in range(n):
        samp = RNG.choice(tasks, size=len(tasks), replace=True)
        rows = np.concatenate([idx[t] for t in samp])
        d = df.loc[rows].copy()
        # make duplicated tasks distinct groups
        d[group] = np.repeat(np.arange(len(samp)), [len(idx[t]) for t in samp])
        vals.append(fn(d))
    return float(np.nanpercentile(vals, 2.5)), float(np.nanpercentile(vals, 97.5))


def pooled_auroc(df, col, label="failed"):
    return roc_auc_score(df[label], df[col])


def main(data, out):
    os.makedirs(out, exist_ok=True)
    runs = pd.read_parquet(os.path.join(data, "runs.parquet"))
    steps = pd.read_parquet(os.path.join(data, "steps.parquet"))
    R = {}

    # ---------- dataset ----------
    # the main analysis covers leaderboard submissions only; runs found in the bucket but not listed
    # on the leaderboard (scripts/download.py EXTRA) are used only in analyze_swebench_repeats.py
    from download import EXTRA
    runs = runs[(runs.n_steps > 0) & ~runs.submission.isin(EXTRA)].copy()
    lab = runs[runs.resolved.notna()].copy()
    lab["resolved"] = lab.resolved.astype(bool)
    lab["failed"] = (~lab.resolved).astype(int)
    lab["split"] = lab.instance_id.map(split_of)
    per_sub = lab.groupby("submission").agg(
        model=("model", "first"), version=("scaffold_version", "first"), runs=("instance_id", "size"),
        resolve_rate=("resolved", "mean"), reported=("reported_resolved_pct", "first"),
        mean_steps=("n_steps", "mean"), mean_cost=("cost", "mean"),
        waste_step_rate=("n_wasted", "sum"), steps_total=("n_steps", "sum"),
        waste_cost_direct=("waste_cost_share_direct", "mean"), waste_cost_upper=("waste_cost_share_upper", "mean"),
    )
    per_sub["waste_step_rate"] = per_sub.waste_step_rate / per_sub.steps_total
    per_sub = per_sub.drop(columns="steps_total").sort_values("resolve_rate")
    # keep submissions whose labels match the leaderboard (within 3 points) and cover >=450 tasks
    per_sub["label_ok"] = (per_sub.runs >= 450) & (
        per_sub.reported.isna() | ((per_sub.resolve_rate * 100 - per_sub.reported.astype(float)).abs() <= 3.0)
    )
    per_sub.to_csv(os.path.join(out, "per_submission.csv"))
    keep = per_sub.index[per_sub.label_ok]
    lab = lab[lab.submission.isin(keep)].copy()
    steps = steps[steps.submission.isin(keep)]
    R["dataset"] = dict(
        submissions_downloaded=int(runs.submission.nunique()), runs_downloaded=int(len(runs)),
        submissions_used=int(len(keep)), runs_used=int(len(lab)), tasks=int(lab.instance_id.nunique()),
        steps=int(len(steps)), resolve_rate=float(lab.resolved.mean()),
        tasks_with_both_outcomes=int((lab.groupby("instance_id").resolved.agg(["min", "max"]).pipe(lambda x: x["min"] != x["max"])).sum()),
        mean_runs_per_task=float(lab.groupby("instance_id").size().mean()),
    )

    # ---------- RQ1: prevalence and cost ----------
    s_lab = steps.merge(lab[["submission", "instance_id", "resolved", "cost"]], on=["submission", "instance_id"])
    by_type = {w: float(s_lab[f"w_{w}"].mean()) for w in WASTE_ORDER}
    lab["dollars_wasted_direct"] = lab.cost * lab.waste_cost_share_direct
    lab["dollars_wasted_upper"] = lab.cost * lab.waste_cost_share_upper
    R["prevalence"] = dict(
        step_waste_rate=float(s_lab.wasted.mean()),
        step_rate_by_type=by_type,
        primary_share=s_lab.waste_primary.value_counts(normalize=True).to_dict(),
        runs_with_any_waste=float((lab.n_wasted > 0).mean()),
        run_waste_rate_median=float((lab.n_wasted / lab.n_steps).median()),
        cost_share_direct_mean=float(lab.waste_cost_share_direct.mean()),
        cost_share_upper_mean=float(lab.waste_cost_share_upper.mean()),
        dollars_total=float(lab.cost.sum()),
        dollars_wasted_direct=float(lab.dollars_wasted_direct.sum()),
        dollars_wasted_upper=float(lab.dollars_wasted_upper.sum()),
        waste_rate_resolved=float(s_lab[s_lab.resolved].wasted.mean()),
        waste_rate_failed=float(s_lab[~s_lab.resolved].wasted.mean()),
    )
    ps = per_sub.loc[keep]
    rho, p = stats.spearmanr(ps.resolve_rate, ps.waste_step_rate)
    R["prevalence"]["model_level_spearman_resolve_vs_waste"] = dict(rho=float(rho), p=float(p), n=int(len(ps)))

    # ---------- RQ2: does waste predict failure? (whole run) ----------
    lab["waste_rate"] = lab.n_wasted / lab.n_steps
    lab["log_steps"] = np.log1p(lab.n_steps)
    for w in WASTE_ORDER:
        lab[f"rate_{w}"] = lab[f"n_{w}"] / lab.n_steps
    full = {}
    for col in ["waste_rate", "n_wasted", "log_steps"] + [f"rate_{w}" for w in WASTE_ORDER]:
        st, pairs = same_task_auroc(lab, col)
        full[col] = dict(pooled=float(pooled_auroc(lab, col)), same_task=float(st))
    ci = boot_ci(lab, lambda d: same_task_auroc(d, "waste_rate")[0], n=300)
    full["waste_rate"]["same_task_ci95"] = ci
    full["_pairs"] = pairs
    # same task AND same model family is impossible (1 run per model x task); instead control model
    # strength: residualise waste_rate on submission means
    lab["waste_rate_model_centered"] = lab.waste_rate - lab.groupby("submission").waste_rate.transform("mean")
    st, _ = same_task_auroc(lab, "waste_rate_model_centered")
    full["waste_rate_model_centered"] = dict(pooled=float(pooled_auroc(lab, "waste_rate_model_centered")), same_task=float(st))
    R["full_run"] = full

    # ---------- RQ2b: controlled test: conditional logit, strata = task, model fixed effects ----------
    # Does waste carry information about failure beyond (task difficulty, model strength)?
    from statsmodels.discrete.conditional_models import ConditionalLogit
    ctrl = {}
    mdum = pd.get_dummies(lab.submission, drop_first=True).astype(float)
    mix = lab.groupby("instance_id").failed.transform(lambda x: x.min() != x.max())
    for feat in ["waste_rate", "log_steps"] + [f"rate_{w}" for w in WASTE_ORDER]:
        d = lab[mix]
        z = (d[feat] - d[feat].mean()) / (d[feat].std() + 1e-12)
        Xf = pd.concat([z.rename(feat), mdum.loc[d.index]], axis=1)
        Xf = Xf.loc[:, Xf.std() > 0]
        try:
            fit = ConditionalLogit(d.failed.values, Xf.values, groups=d.instance_id.values).fit(disp=0, method="bfgs", maxiter=400)
            j = list(Xf.columns).index(feat)
            ctrl[feat] = dict(odds_ratio_per_sd=float(np.exp(fit.params[j])), coef=float(fit.params[j]),
                              se=float(fit.bse[j]), p=float(fit.pvalues[j]), n=int(len(d)))
        except Exception as e:  # report, don't hide
            ctrl[feat] = dict(error=repr(e)[:200])
    # robustness: transforms of waste rate (heavy tail: a few runs are almost all format errors)
    lab["waste_rate_log1p"] = np.log1p(lab.waste_rate * 100)
    lab["waste_rate_pct_in_model"] = lab.groupby("submission").waste_rate.rank(pct=True)
    st, _ = same_task_auroc(lab, "waste_rate_pct_in_model")
    full["waste_rate_pct_in_model"] = dict(same_task=float(st))
    for feat, sub in [("waste_rate_log1p", lab), ("waste_rate_pct_in_model", lab), ("waste_rate", lab[lab.waste_rate <= 0.5])]:
        d = sub[mix.loc[sub.index]]
        z = (d[feat] - d[feat].mean()) / (d[feat].std() + 1e-12)
        Xf = pd.concat([z.rename("f"), mdum.loc[d.index]], axis=1)
        Xf = Xf.loc[:, Xf.std() > 0]
        fit = ConditionalLogit(d.failed.values, Xf.values, groups=d.instance_id.values).fit(disp=0, method="bfgs", maxiter=400)
        key = feat if sub is lab else "waste_rate_trimmed_le_0.5"
        ctrl[key] = dict(odds_ratio_per_sd=float(np.exp(fit.params[0])), coef=float(fit.params[0]),
                         se=float(fit.bse[0]), p=float(fit.pvalues[0]), n=int(len(d)))
    R["controlled_full_run"] = ctrl

    # ---------- RQ3: early warning from a fixed-length prefix ----------
    # features from the first k steps only; runs shorter than or equal to k are excluded
    # (they already ended), and that exclusion is reported.
    early = {}
    s_sorted = steps.sort_values(["submission", "instance_id", "step"])
    model_dummies = pd.get_dummies(lab.submission, prefix="m").astype(float)
    lab_m = pd.concat([lab, model_dummies], axis=1)
    for k in [5, 10, 15, 20, 30]:
        pre = s_sorted[s_sorted.step < k]
        agg = pre.groupby(["submission", "instance_id"]).agg(
            pk_wasted=("wasted", "sum"), **{f"pk_{w}": (f"w_{w}", "sum") for w in WASTE_ORDER},
            pk_obs=("obs_chars", "sum"), pk_err=("returncode", lambda x: float(((x.notna()) & (x != 0)).sum())),
            pk_edit=("kind", lambda x: float((x == "edit").sum())), pk_run=("kind", lambda x: float((x == "run").sum())),
        ).reset_index()
        d = lab_m[lab_m.n_steps > k].merge(agg, on=["submission", "instance_id"])
        excluded = 1 - len(d) / len(lab_m)
        waste_feats = ["pk_wasted"] + [f"pk_{w}" for w in WASTE_ORDER]
        other_feats = ["pk_obs", "pk_err", "pk_edit", "pk_run"]
        mcols = list(model_dummies.columns)
        res = dict(runs=int(len(d)), excluded_share=float(excluded), fail_rate=float(d.failed.mean()))
        dev, test = d[d.split == "dev"], d[d.split == "test"].copy()
        for name, feats in [("waste_only", waste_feats), ("waste+activity", waste_feats + other_feats),
                            ("model_only", mcols), ("model+waste", mcols + waste_feats),
                            ("model+waste+activity", mcols + waste_feats + other_feats)]:
            X = dev[feats].astype(float).values
            mu, sd = X.mean(0), X.std(0) + 1e-9
            clf = LogisticRegression(max_iter=2000, C=1.0).fit((X - mu) / sd, dev.failed)
            test[f"p_{name}"] = clf.predict_proba((test[feats].astype(float).values - mu) / sd)[:, 1]
            st, _ = same_task_auroc(test, f"p_{name}")
            res[name] = dict(pooled_test=float(roc_auc_score(test.failed, test[f"p_{name}"])), same_task_test=float(st))
        # raw single signal, no fitting
        st, _ = same_task_auroc(test, "pk_wasted")
        res["raw_pk_wasted"] = dict(pooled_test=float(roc_auc_score(test.failed, test.pk_wasted)), same_task_test=float(st))
        early[k] = res
    R["early_warning"] = early

    # ---------- RQ4: a stop rule: stop a run once it has accumulated m wasted steps ----------
    # Savings = share of the run's call weight after the stop point. Cost = resolved runs killed.
    s2 = s_sorted.merge(lab[["submission", "instance_id", "resolved", "split"]], on=["submission", "instance_id"])
    s2["cum_waste"] = s2.groupby(["submission", "instance_id"]).wasted.cumsum()
    s2["cum_weight"] = s2.groupby(["submission", "instance_id"]).weight.cumsum()
    tot = s2.groupby(["submission", "instance_id"]).weight.transform("sum")
    s2["after_share"] = 1 - s2.cum_weight / tot
    rule = []
    for sp in ["dev", "test"]:
        dd = s2[s2.split == sp]
        nruns = dd.groupby(["submission", "instance_id"]).ngroups
        n_res = int(lab[(lab.split == sp)].resolved.sum())
        total_w = dd.weight.sum()
        for m in [2, 3, 4, 5, 6, 8, 10, 15]:
            first = dd[dd.cum_waste >= m].groupby(["submission", "instance_id"]).head(1)
            saved_w = (first.after_share * tot.loc[first.index]).sum()
            killed_res = int(first.resolved.sum())
            rule.append(dict(split=sp, m=m, runs_stopped=float(len(first) / nruns), weight_saved=float(saved_w / total_w),
                             resolved_lost=float(killed_res / max(n_res, 1)),
                             fail_rate_of_stopped=float(1 - first.resolved.mean()) if len(first) else float("nan")))
        # baseline: plain step cap at L steps (no waste information)
        for L in [20, 30, 40, 50, 60, 80, 100, 125, 150, 200]:
            first = dd[dd.step == L].groupby(["submission", "instance_id"]).head(1)
            saved_w = (first.after_share * tot.loc[first.index]).sum() + first.weight.sum()
            rule.append(dict(split=sp, m=None, cap=L, runs_stopped=float(len(first) / nruns),
                             weight_saved=float(saved_w / total_w),
                             resolved_lost=float(first.resolved.sum() / max(n_res, 1)),
                             fail_rate_of_stopped=float(1 - first.resolved.mean()) if len(first) else float("nan")))
    rule = pd.DataFrame(rule)
    rule.to_csv(os.path.join(out, "stop_rule.csv"), index=False)
    # pick m on dev: max savings with <=2% of resolved runs lost; report test at that m
    devr = rule[(rule.split == "dev") & (rule.resolved_lost <= 0.02) & rule.m.notna()]
    m_star = int(devr.sort_values("weight_saved", ascending=False).m.iloc[0]) if len(devr) else None
    devc = rule[(rule.split == "dev") & (rule.resolved_lost <= 0.02) & rule.m.isna()]
    cap_star = int(devc.sort_values("weight_saved", ascending=False).cap.iloc[0]) if len(devc) else None
    R["stop_rule"] = dict(m_star_dev=m_star,
                          test_at_m_star=rule[(rule.split == "test") & (rule.m == m_star)].to_dict("records"),
                          cap_star_dev=cap_star,
                          test_at_cap_star=rule[(rule.split == "test") & (rule.cap == cap_star)].to_dict("records"))
    # caveat: a stopped run might still have resolved had it continued; and a 'killed' run's tokens could be
    # spent on a retry. The simulation counts tokens only.

    # ---------- figures ----------
    fig, ax = plt.subplots(figsize=(6, 4.2))
    ax.scatter(ps.resolve_rate * 100, ps.waste_step_rate * 100, s=22, color="#3b6ea8")
    for name, r in ps.iterrows():
        if r.waste_step_rate > ps.waste_step_rate.quantile(0.85) or r.resolve_rate > ps.resolve_rate.quantile(0.9):
            ax.annotate(str(r.model)[:22], (r.resolve_rate * 100, r.waste_step_rate * 100), fontsize=7, xytext=(3, 2), textcoords="offset points")
    ax.set_xlabel("Resolved on SWE-bench Verified (%)")
    ax.set_ylabel("Wasted steps (% of all steps)")
    ax.set_title(f"Model-level: stronger models waste less (Spearman ρ={rho:.2f})", fontsize=10)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_waste_vs_resolve.png"), dpi=200)

    fig, ax = plt.subplots(figsize=(6, 4.2))
    ks = sorted(early)
    for name, c in [("model+waste+activity", "#3b6ea8"), ("waste_only", "#d08c2f"), ("model_only", "#888888")]:
        ax.plot(ks, [early[k][name]["pooled_test"] for k in ks], "--", color=c, alpha=0.6)
        ax.plot(ks, [early[k][name]["same_task_test"] for k in ks], "-o", color=c, label=name)
    ax.axhline(0.5, color="black", lw=0.8)
    ax.set_xlabel("Prefix length k (steps seen)")
    ax.set_ylabel("AUROC for failure (test tasks)")
    ax.set_title("Solid: same-task AUROC. Dashed: pooled AUROC.", fontsize=10)
    ax.legend(fontsize=8, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_early_warning.png"), dpi=200)

    fig, ax = plt.subplots(figsize=(6, 4.2))
    t = rule[(rule.split == "test") & rule.m.notna()]
    c = rule[(rule.split == "test") & rule.m.isna()]
    ax.plot(t.resolved_lost * 100, t.weight_saved * 100, "-o", color="#3b6ea8", label="stop after m wasted steps")
    ax.plot(c.resolved_lost * 100, c.weight_saved * 100, "-s", color="#999999", label="plain step cap L")
    for _, r in t.iterrows():
        ax.annotate(f"m={int(r.m)}", (r.resolved_lost * 100, r.weight_saved * 100), fontsize=7, xytext=(3, 2), textcoords="offset points")
    for _, r in c.iterrows():
        ax.annotate(f"L={int(r.cap)}", (r.resolved_lost * 100, r.weight_saved * 100), fontsize=7, color="#777", xytext=(3, -8), textcoords="offset points")
    ax.legend(fontsize=8, frameon=False)
    ax.set_xlim(0, 30)
    ax.set_xlabel("Resolved runs that would be stopped (%)")
    ax.set_ylabel("Token-weighted compute saved (%)")
    ax.set_title("Stop rules on test tasks: waste-based vs step cap", fontsize=10)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "fig_stop_rule.png"), dpi=200)

    json.dump(R, open(os.path.join(out, "results.json"), "w"), indent=1, default=float)
    print(json.dumps(R, indent=1, default=float))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
