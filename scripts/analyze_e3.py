"""E3 analysis (docs/novelty_plan.md, fixed 2026-12-23): how much of a run's fate is decided by step k?

Unit: a *prefix* = (task, source attempt, k); its branches are M independent continuations.
Groups: (model, task). Main analysis: faithful prefixes (every branch's replay matched the recorded
outputs); sensitivity: all prefixes. Rows that ended in a runner error (exit "Error") are left out
and counted.

Per k:
1. **Fate share F_k:** between-prefix variance of p(success | prefix) over p(1 - p), within group,
   by moments with the binomial correction (sample variance of the branch success rates minus the
   mean of p^(1 - p^)/(m - 1)), pooled over groups weighted by their number of prefixes; groups
   need at least 2 prefixes. 95% task-cluster bootstrap (1,000, seed 0).
2. **Oracle monitor AUROC A*_k:** within-group AUROC of 1 - (branch success rate) for the source
   run's failure (Mann-Whitney, ties 1/2, pooled over groups), groups with both outcomes among the
   prefixes alive at k. Also the value implied by F_k under a beta-binomial (per group mean, pooled
   F_k), weighted by p(1 - p).
3. **Monitors on the same prefixes:** within-group AUROC of the prefix's waste rate at k for the
   source run's failure. (StopLoss is not run: N3 found it does not transfer. M1 needs its feature
   extractor ported to live trajectories; reported when done.)
4. **Waste already incurred:** conditional logistic regression (task strata) of branch success on
   the prefix's flagged-waste count at k; odds ratio per wasted step with a task bootstrap CI.

Readings fixed in advance: A*_k <= 0.6 at k = 5 and 20 -> the outcome is mostly not decided early;
A*_k >= 0.7 with monitors near 0.5 -> the information is in the prefix and monitors miss it
(reported prominently); in between, A*_k minus the monitors is the room left for a better monitor.

Usage: python scripts/analyze_e3.py runs/e3_20b [results/e3_20b]
"""
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from drw.branching import state_faithful  # noqa: E402

N_BOOT, N_BOOT_OR, SEED = 1000, 200, 0


def load(d: Path) -> tuple[pd.DataFrame, dict]:
    rows = []
    for ln in (d / "results.jsonl").read_text().splitlines():
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            pass
    r = pd.DataFrame(rows).drop_duplicates(["task", "run", "k", "b"])
    plan = pd.DataFrame([json.loads(x) for x in (d / "plan.jsonl").read_text().splitlines() if x.strip()])
    checks = dict(plan_jobs=len(plan), rows=len(r), runner_errors=int((r.exit_status == "Error").sum()))
    r = r[r.exit_status != "Error"]
    r = r.merge(plan[["task", "run", "k", "b", "prefix_steps", "prefix_wasted"]], on=["task", "run", "k", "b"], how="left")
    pre = r.groupby(["task", "run", "k"]).agg(m=("b", "size"), y=("resolved", "sum"), src_resolved=("src_resolved", "first"),
                                              faithful=("faithful", "all"), prefix_steps=("prefix_steps", "first"),
                                              prefix_wasted=("prefix_wasted", "first")).reset_index()
    pre["p"] = pre.y / pre.m
    pre["src_failed"] = (~pre.src_resolved.astype(bool)).astype(int)
    pre["waste_rate"] = pre.prefix_wasted / pre.prefix_steps.clip(lower=1)
    checks["prefixes"] = len(pre)
    checks["faithful_share_by_k"] = {int(k): round(float(g.faithful.mean()), 3) for k, g in pre.groupby("k")}
    sf = state_faithful_prefixes(d, r, plan)
    if sf is not None:
        pre["state_faithful"] = [bool(f or sf.get((t, u, k), False)) for t, u, k, f in zip(pre.task, pre.run, pre.k, pre.faithful)]
        checks["state_faithful_share_by_k (post hoc)"] = {int(k): round(float(g.state_faithful.mean()), 3) for k, g in pre.groupby("k")}
    return r, pre, checks


def state_faithful_prefixes(d: Path, r: pd.DataFrame, plan: pd.DataFrame):
    """Post hoc (docs/decisions.md 2026-12-24): a prefix whose replay mismatches lie only in read-only
    commands (e.g. grep -R | head walking directories in another order) starts from the same files.
    A prefix counts if some branch's full mismatch list is known and every known list is read-only."""
    try:
        src = Path(json.loads((d / "plan_meta.json").read_text())["source_dir"])
        paths = {(t, u): p for t, u, p in plan[["task", "run", "src_traj"]].drop_duplicates(["task", "run"]).itertuples(index=False)}
    except (OSError, KeyError):
        return None
    cache, verdicts = {}, {}
    for row in r.itertuples(index=False):
        if row.faithful or not isinstance(row.fidelity, dict):
            continue
        key = (row.task, row.run)
        if key not in cache:
            try:
                cache[key] = json.loads((src / paths[key]).read_text())["messages"]
            except (OSError, KeyError):
                return None
        verdicts.setdefault((row.task, row.run, row.k), []).append(state_faithful(cache[key], row.fidelity))
    rc = d / "replay_check.jsonl"  # scripts/e3_replay_check.py: one fresh replay of prefixes left unknown
    if rc.exists():
        for x in map(json.loads, filter(None, rc.read_text().splitlines())):
            if not x.get("was_known"):
                verdicts.setdefault((x["task"], x["run"], x["k"]), []).append(x["state_faithful"])
    return {p: any(v is True for v in vs) and not any(v is False for v in vs) for p, vs in verdicts.items()}


def fate_parts(pre: pd.DataFrame) -> pd.DataFrame:
    """Per group: n prefixes, numerator (between-prefix variance) and denominator (p(1-p))."""
    out = []
    for t, g in pre[pre.m >= 2].groupby("task"):
        if len(g) < 2:
            continue
        p, m = g.p.values, g.m.values
        num = np.var(p, ddof=1) - np.mean(p * (1 - p) / (m - 1))
        pb = p.mean()
        out.append(dict(task=t, n=len(g), num=num, den=pb * (1 - pb), pbar=pb))
    return pd.DataFrame(out)


def pooled_f(parts: pd.DataFrame) -> float:
    d = (parts.n * parts.den).sum()
    return float((parts.n * parts.num).sum() / d) if d > 0 else float("nan")


def auc_parts(pre: pd.DataFrame, score: str) -> pd.DataFrame:
    """Per group: Mann-Whitney U and pairs for score predicting source failure."""
    out = []
    for t, g in pre.groupby("task"):
        f, s = g[g.src_failed == 1][score].values, g[g.src_failed == 0][score].values
        if len(f) and len(s):
            u = (f[:, None] > s[None, :]).sum() + 0.5 * (f[:, None] == s[None, :]).sum()
            out.append(dict(task=t, u=u, pairs=len(f) * len(s)))
    return pd.DataFrame(out)


def implied_auc(pbars: np.ndarray, rho: float) -> float:
    """AUROC of the true p(success | prefix) for the outcome, Beta with mean pbar and ICC rho; pooled by pbar(1-pbar)."""
    if not np.isfinite(rho) or rho <= 0:
        return 0.5
    rho = min(rho, 0.999)
    from scipy.stats import beta
    x = np.linspace(0.0005, 0.9995, 2000)
    vals, w = [], []
    for pb in pbars:
        if not 0 < pb < 1:
            continue
        a, b = pb * (1 - rho) / rho, (1 - pb) * (1 - rho) / rho
        f = beta.pdf(x, a, b)
        f = f / f.sum()
        fs, ff = x * f / (x * f).sum(), (1 - x) * f / ((1 - x) * f).sum()  # p among successes / failures
        cdf_f = np.cumsum(ff)
        vals.append(float((fs * (cdf_f - ff / 2)).sum()))  # P(p_succ > p_fail) with ties halved
        w.append(pb * (1 - pb))
    return float(np.average(vals, weights=w)) if vals else 0.5


def waste_or(r: pd.DataFrame, tasks=None) -> float:
    from statsmodels.discrete.conditional_models import ConditionalLogit
    if tasks is None:
        d = r
    else:
        by = {t: g for t, g in r.groupby("task")}
        d = pd.concat([by[t].assign(task=i) for i, t in enumerate(tasks) if t in by])
    v = d.groupby("task").resolved.transform("nunique") > 1
    d = d[v]
    if d.empty or d.prefix_wasted.nunique() < 2:
        return float("nan")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fit = ConditionalLogit(d.resolved.astype(int).values, d[["prefix_wasted"]].astype(float).values,
                               groups=d.task.values).fit(disp=0)
    return float(np.exp(fit.params[0]))


def per_k(r: pd.DataFrame, pre: pd.DataFrame, rng) -> dict:
    tasks = pre.task.unique()
    parts = fate_parts(pre)
    a_star, a_waste = auc_parts(pre.assign(s=1 - pre.p), "s"), auc_parts(pre, "waste_rate")
    F = pooled_f(parts)
    res = dict(prefixes=len(pre), groups=len(tasks), groups_for_F=len(parts), groups_for_auc=len(a_star),
               F=round(F, 3), A_star=round(a_star.u.sum() / a_star.pairs.sum(), 3) if len(a_star) else None,
               A_star_implied=round(implied_auc(parts.pbar.values, F), 3) if len(parts) else None,
               waste_rate_auc=round(a_waste.u.sum() / a_waste.pairs.sum(), 3) if len(a_waste) else None,
               mean_branch_success=round(float(pre.p.mean()), 3))
    bs = {"F": [], "A_star": [], "waste_rate_auc": []}
    pi, ai, wi = parts.set_index("task"), a_star.set_index("task"), a_waste.set_index("task")
    for _ in range(N_BOOT):
        s = rng.choice(tasks, len(tasks))
        p = pi.reindex([t for t in s if t in pi.index])
        bs["F"].append(pooled_f(p) if len(p) else np.nan)
        a = ai.reindex([t for t in s if t in ai.index])
        bs["A_star"].append(a.u.sum() / a.pairs.sum() if len(a) else np.nan)
        w = wi.reindex([t for t in s if t in wi.index])
        bs["waste_rate_auc"].append(w.u.sum() / w.pairs.sum() if len(w) else np.nan)
    for k, v in bs.items():
        v = np.array(v, float)
        res[f"{k}_ci95"] = [round(float(np.nanquantile(v, q)), 3) for q in (0.025, 0.975)] if np.isfinite(v).any() else None
    orr = waste_or(r)
    boots = [waste_or(r, rng.choice(tasks, len(tasks))) for _ in range(N_BOOT_OR)]
    res["waste_odds_ratio_per_step"] = round(orr, 3) if np.isfinite(orr) else None
    res["waste_odds_ratio_ci95"] = [round(float(np.nanquantile(boots, q)), 3) for q in (0.025, 0.975)] if np.isfinite(boots).any() else None
    return res


def reading(main: dict) -> str:
    a = {k: v.get("A_star") for k, v in main.items()}
    early = [a.get(5), a.get(20)]
    if all(x is not None and x <= 0.6 for x in early):
        return "A*_k <= 0.6 at k = 5 and 20: early in a run the outcome is mostly not decided yet."
    if any(x is not None and x >= 0.7 for x in a.values()):
        return "A*_k >= 0.7 at some k: the information is in the prefix; compare with the monitors (pre-registered reversal case)."
    return "A*_k between 0.6 and 0.7: the gap between A*_k and the monitors is the room left for a better monitor."


def main(d, out_dir=None):
    d = Path(d)
    r, pre, checks = load(d)
    rng = np.random.default_rng(SEED)
    res = dict(run_dir=str(d), checks=checks, main={}, all_prefixes={})
    sets = [("main", pre.faithful), ("all_prefixes", pd.Series(True, index=pre.index))]
    if "state_faithful" in pre:
        res["state_faithful_post_hoc"] = {}
        sets.append(("state_faithful_post_hoc", pre.state_faithful))
    for lab, keep in sets:
        for k, g in pre[keep].groupby("k"):
            rk = r[(r.k == k) & r.set_index(["task", "run"]).index.isin(g.set_index(["task", "run"]).index)]
            res[lab][int(k)] = per_k(rk, g, rng)
    res["reading"] = reading(res["main"])
    L = [f"# E3 analysis ({d})", "", f"Checks: {json.dumps(checks)}", "",
         "| k | prefixes | F_k [95% CI] | A*_k [95% CI] | A*_k implied | waste-rate AUROC [95% CI] | waste OR/step [95% CI] | branch success |",
         "|---|---|---|---|---|---|---|---|"]
    tag = {"main": "", "all_prefixes": " (all)", "state_faithful_post_hoc": " (state-faithful, post hoc)"}
    for lab, _ in sets:
        for k, v in res[lab].items():
            L.append(f"| {k}{tag[lab]} | {v['prefixes']} | {v['F']} {v['F_ci95']} | {v['A_star']} {v['A_star_ci95']} | "
                     f"{v['A_star_implied']} | {v['waste_rate_auc']} {v['waste_rate_auc_ci95']} | {v['waste_odds_ratio_per_step']} "
                     f"{v['waste_odds_ratio_ci95']} | {v['mean_branch_success']} |")
    L += ["", f"Reading (fixed in advance): {res['reading']}"]
    if "state_faithful_post_hoc" in res:
        L += ["", "Post hoc (added after the first status showed half the replays unfaithful, before any outcome "
              "was looked at): 'state-faithful' also keeps prefixes whose replay differed only in the output of "
              "read-only commands (drw.branching.read_only). The fixed reading applies to the main rows only."]
    md = "\n".join(L) + "\n"
    print(md)
    if out_dir:
        o = Path(out_dir)
        o.mkdir(parents=True, exist_ok=True)
        (o / "analysis.json").write_text(json.dumps(res, indent=1, default=float))
        (o / "summary.md").write_text(md)


if __name__ == "__main__":
    main(*sys.argv[1:])
