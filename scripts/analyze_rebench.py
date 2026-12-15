"""Same-model, same-task test on SWE-rebench (5 independent runs per config x task).

Usage: uv run python scripts/analyze_rebench.py data results [tag]
  tag: rebench (default, python_spring2026) or rebench_ml (multilingual_2026_07)

Groups: one group = (agent config, task), holding that config's 5 runs of that task.
"Same-config AUROC": AUROC computed inside groups with both outcomes, averaged with
weights = #(resolved, failed) pairs. Task difficulty and model strength are both held
fixed by construction; only run-to-run variation is left.
Tasks are split 70/30 (seeded hash) into dev/test; anything fitted or tuned uses dev only.
"""
import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402
from statsmodels.discrete.conditional_models import ConditionalLogit  # noqa: E402

sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from analyze import boot_ci, same_task_auroc, split_of  # noqa: E402
from drw.waste import WASTE_ORDER  # noqa: E402

K_LIST = [5, 10, 15, 20, 30]


def clogit(d, cols, group="grp"):
    X = d[cols].astype(float)
    X = (X - X.mean()) / (X.std() + 1e-12)
    fit = ConditionalLogit(d.failed.values, X.values, groups=d[group].values).fit(disp=0, method="bfgs", maxiter=500)
    return {c: dict(odds_ratio_per_sd=float(np.exp(fit.params[i])), p=float(fit.pvalues[i])) for i, c in enumerate(cols)}


def main(data, out, tag="rebench"):
    runs = pd.read_parquet(os.path.join(data, f"{tag}_runs.parquet"))
    steps = pd.read_parquet(os.path.join(data, f"{tag}_steps.parquet"))
    R = {}
    runs = runs[runs.n_steps > 0].copy()
    runs["resolved"] = runs.resolved.astype(bool)
    runs["failed"] = (~runs.resolved).astype(int)
    runs["grp"] = runs.agent_config_id + "|" + runs.instance_id
    runs["split"] = runs.instance_id.map(split_of)
    runs["waste_rate"] = runs.n_wasted / runs.n_steps
    runs["log_steps"] = np.log1p(runs.n_steps)
    runs["waste_rate_log1p"] = np.log1p(runs.waste_rate * 100)
    for w in WASTE_ORDER:
        runs[f"rate_{w}"] = runs[f"n_{w}"] / runs.n_steps
    mixed = runs.groupby("grp").failed.transform(lambda x: x.min() != x.max())
    R["dataset"] = dict(runs=int(len(runs)), configs=int(runs.agent_config_id.nunique()), tasks=int(runs.instance_id.nunique()),
                        steps=int(len(steps)), resolve_rate=float(runs.resolved.mean()),
                        groups=int(runs.grp.nunique()), mixed_groups=int(runs[mixed].grp.nunique()),
                        runs_in_mixed_groups=int(mixed.sum()), runs_per_group=float(runs.groupby("grp").size().mean()))

    # ---------- prevalence and cost ----------
    s = steps.merge(runs[["trajectory_id", "resolved"]], on="trajectory_id")
    paid = runs[runs.cost.fillna(0) > 0]
    R["prevalence"] = dict(
        step_waste_rate=float(s.wasted.mean()),
        step_rate_by_type={w: float(s[f"w_{w}"].mean()) for w in WASTE_ORDER},
        primary_share=s.waste_primary.value_counts(normalize=True).to_dict(),
        runs_with_any_waste=float((runs.n_wasted > 0).mean()),
        cost_share_direct_mean=float(runs.waste_cost_share_direct.mean()),
        cost_share_upper_mean=float(runs.waste_cost_share_upper.mean()),
        dollars_total_paid_configs=float(paid.cost.sum()),
        dollars_wasted_direct=float((paid.cost * paid.waste_cost_share_direct).sum()),
        dollars_wasted_upper=float((paid.cost * paid.waste_cost_share_upper).sum()),
        waste_rate_resolved=float(s[s.resolved].wasted.mean()), waste_rate_failed=float(s[~s.resolved].wasted.mean()),
    )
    per_cfg = runs.groupby("agent_config_id").agg(resolve_rate=("resolved", "mean"), waste=("n_wasted", "sum"),
                                                  steps=("n_steps", "sum"), mean_steps=("n_steps", "mean"),
                                                  cost=("cost", "sum"))
    per_cfg["waste_step_rate"] = per_cfg.waste / per_cfg.steps
    per_cfg.drop(columns=["waste", "steps"]).to_csv(os.path.join(out, f"{tag}_per_config.csv"))
    from scipy.stats import spearmanr
    rho, p = spearmanr(per_cfg.resolve_rate, per_cfg.waste_step_rate)
    R["prevalence"]["config_level_spearman_resolve_vs_waste"] = dict(rho=float(rho), p=float(p), n=int(len(per_cfg)))

    # ---------- whole-run discrimination: three levels of control ----------
    lv = {}
    runs["waste_rate_pct_in_cfg"] = runs.groupby("agent_config_id").waste_rate.rank(pct=True)
    for col in ["waste_rate", "n_wasted", "log_steps"] + [f"rate_{w}" for w in WASTE_ORDER]:
        lv[col] = dict(pooled=float(roc_auc_score(runs.failed, runs[col])),
                       same_task_any_model=float(same_task_auroc(runs, col, group="instance_id")[0]),
                       same_config_same_task=float(same_task_auroc(runs, col, group="grp")[0]))
    lv["waste_rate"]["same_config_same_task_ci95"] = boot_ci(
        runs, lambda d: same_task_auroc(d, "waste_rate", group="grp")[0], n=300, group="grp")
    lv["log_steps"]["same_config_same_task_ci95"] = boot_ci(
        runs, lambda d: same_task_auroc(d, "log_steps", group="grp")[0], n=300, group="grp")
    lv["waste_rate_pct_in_cfg"] = dict(same_task_any_model=float(same_task_auroc(runs, "waste_rate_pct_in_cfg", group="instance_id")[0]))
    R["whole_run"] = lv
    d = runs[mixed]
    R["clogit_same_config_same_task"] = dict(
        waste_rate=clogit(d, ["waste_rate"]), waste_rate_log1p=clogit(d, ["waste_rate_log1p"]),
        log_steps=clogit(d, ["log_steps"]), waste_and_length=clogit(d, ["waste_rate", "log_steps"]),
        by_type=clogit(d, [f"rate_{w}" for w in WASTE_ORDER if d[f"rate_{w}"].std() > 0]),
        n=int(len(d)))

    # ---------- early warning from the first k steps ----------
    ss = steps.sort_values(["trajectory_id", "step"])
    early = {}
    for k in K_LIST:
        pre = ss[ss.step < k]
        agg = pre.groupby("trajectory_id").agg(
            pk_wasted=("wasted", "sum"), **{f"pk_{w}": (f"w_{w}", "sum") for w in WASTE_ORDER},
            pk_obs=("obs_chars", "sum"), pk_err=("returncode", lambda x: float(((x.notna()) & (x != 0)).sum())),
            pk_edit=("kind", lambda x: float((x == "edit").sum())), pk_run=("kind", lambda x: float((x == "run").sum())),
            pk_search=("kind", lambda x: float((x.isin(["search", "view"])).sum())),
        ).reset_index()
        dk = runs[runs.n_steps > k].merge(agg, on="trajectory_id")
        res = dict(runs=int(len(dk)), excluded_share=float(1 - len(dk) / len(runs)), fail_rate=float(dk.failed.mean()))
        res["raw_pk_wasted"] = dict(same_config_same_task_all=float(same_task_auroc(dk, "pk_wasted", group="grp")[0]))
        waste_f = ["pk_wasted"] + [f"pk_{w}" for w in WASTE_ORDER]
        act_f = ["pk_obs", "pk_err", "pk_edit", "pk_run", "pk_search"]
        dev, test = dk[dk.split == "dev"], dk[dk.split == "test"].copy()
        for name, feats in [("waste", waste_f), ("activity", act_f), ("waste+activity", waste_f + act_f)]:
            X = dev[feats].astype(float).values
            mu, sd = X.mean(0), X.std(0) + 1e-9
            # within-group centring so the classifier learns run-vs-run differences, not task/model effects
            Xc = dev[feats].astype(float) - dev.groupby("grp")[feats].transform("mean")
            clf = LogisticRegression(max_iter=3000).fit((Xc.values) / sd, dev.failed)
            test[f"p_{name}"] = clf.decision_function(test[feats].astype(float).values / sd)
            st, pairs = same_task_auroc(test, f"p_{name}", group="grp")
            res[name] = dict(same_config_same_task_test=float(st), pairs=int(pairs))
        early[k] = res
    R["early_warning"] = early

    # ---------- stop rules with 5 attempts: compute saved vs runs / tasks lost ----------
    ss2 = ss.merge(runs[["trajectory_id", "grp", "resolved", "split"]], on="trajectory_id")
    g = ss2.groupby("trajectory_id")
    ss2["cum_waste"] = g.wasted.cumsum()
    ss2["cum_w"] = g.weight.cumsum()
    tot = g.weight.transform("sum")
    rules = []
    for sp in ["dev", "test"]:
        dd = ss2[ss2.split == sp]
        rr = runs[runs.split == sp]
        total_w = dd.weight.sum()
        n_res = rr.resolved.sum()
        solved_groups = set(rr[rr.resolved].grp)

        def record(first, label, param):
            stopped = set(first.trajectory_id)
            saved = ((tot.loc[first.index] - first.cum_w + first.weight * (label == "cap"))).sum()
            kept = rr[~rr.trajectory_id.isin(stopped)]
            still = set(kept[kept.resolved].grp)
            rules.append(dict(split=sp, rule=label, param=param, runs_stopped=len(stopped) / len(rr),
                              weight_saved=float(saved / total_w),
                              resolved_runs_lost=float(rr[rr.trajectory_id.isin(stopped)].resolved.sum() / n_res),
                              pass_at_5_lost=float(len(solved_groups - still) / max(len(solved_groups), 1))))
        for m in [3, 4, 5, 6, 8, 10, 12, 15, 20, 25]:
            record(dd[dd.cum_waste >= m].groupby("trajectory_id").head(1), "waste", m)
        for L in [30, 40, 50, 60, 70, 80, 100, 120, 150, 200]:
            record(dd[dd.step == L].groupby("trajectory_id").head(1), "cap", L)
    rules = pd.DataFrame(rules)
    rules.to_csv(os.path.join(out, f"{tag}_stop_rule.csv"), index=False)

    def interp(df, target, ycol="weight_saved", xcol="resolved_runs_lost"):
        df = df.sort_values(xcol)
        return float(np.interp(target, df[xcol], df[ycol]))
    cmp = {}
    t = rules[rules.split == "test"]
    for target in [0.01, 0.02, 0.03, 0.05]:
        cmp[f"resolved_runs_lost={target}"] = dict(
            waste=interp(t[t.rule == "waste"], target), cap=interp(t[t.rule == "cap"], target))
    for target in [0.005, 0.01, 0.02]:
        cmp[f"pass@5_lost={target}"] = dict(
            waste=interp(t[t.rule == "waste"], target, xcol="pass_at_5_lost"),
            cap=interp(t[t.rule == "cap"], target, xcol="pass_at_5_lost"))
    R["stop_rule_test_matched"] = cmp

    # ---------- figures ----------
    fig, axes = plt.subplots(1, 2, figsize=(10, 4))
    ax = axes[0]
    labels = ["pooled", "same_task_any_model", "same_config_same_task"]
    nice = ["Pooled", "Same task,\nany model", "Same task,\nsame model"]
    for col, c, lab in [("waste_rate", "#3b6ea8", "waste rate"), ("log_steps", "#999999", "log #steps")]:
        ax.plot(nice, [lv[col][l] for l in labels], "-o", color=c, label=lab)
    ax.axhline(0.5, color="black", lw=0.8)
    ax.set_ylabel("AUROC for failure")
    ax.set_title("Whole run: more control, less signal", fontsize=10)
    ax.legend(frameon=False, fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    ax = axes[1]
    for name, c in [("waste", "#d08c2f"), ("activity", "#999999"), ("waste+activity", "#3b6ea8")]:
        ax.plot(K_LIST, [early[k][name]["same_config_same_task_test"] for k in K_LIST], "-o", color=c, label=name)
    ax.plot(K_LIST, [early[k]["raw_pk_wasted"]["same_config_same_task_all"] for k in K_LIST], "--", color="#d08c2f", alpha=0.6, label="raw waste count")
    ax.axhline(0.5, color="black", lw=0.8)
    ax.set_xlabel("Prefix length k (steps seen)")
    ax.set_ylabel("Same-model same-task AUROC (test)")
    ax.set_title("Early warning across a model's 5 attempts", fontsize=10)
    ax.legend(frameon=False, fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(out, f"fig_{tag}_same_model.png"), dpi=200)

    fig, ax = plt.subplots(figsize=(6, 4.2))
    for rule, c, mk in [("waste", "#3b6ea8", "o"), ("cap", "#999999", "s")]:
        tt = t[t.rule == rule].sort_values("resolved_runs_lost")
        ax.plot(tt.resolved_runs_lost * 100, tt.weight_saved * 100, "-" + mk, color=c,
                label="stop after m wasted steps" if rule == "waste" else "plain step cap")
    ax.set_xlim(0, 25)
    ax.set_xlabel("Resolved runs that would be stopped (%)")
    ax.set_ylabel("Token-weighted compute saved (%)")
    ax.set_title(f"SWE-rebench ({tag}) test tasks: waste rule vs step cap", fontsize=10)
    ax.legend(frameon=False, fontsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(out, f"fig_{tag}_stop_rule.png"), dpi=200)

    json.dump(R, open(os.path.join(out, f"{tag}_results.json"), "w"), indent=1, default=float)
    print(json.dumps(R, indent=1, default=float))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "rebench")
