"""Pre-registered analysis of the waste-intervention experiment (docs/methods_plan.md, docs/decisions.md).

Reads <run_dir>/results.jsonl (and trajs/, infra_errors.jsonl) and reports intervene minus control,
paired by task, with 95% task-cluster bootstrap CIs (2,000 replicates, seed 0):
- primary cost: ratio of mean total tokens (prompt + completion) per run; saving claimed if the
  upper CI bound is below 1;
- primary safety: resolve-rate difference, non-inferior if the lower CI bound is above -4 points;
- secondary: steps, detector-flagged waste (true outputs), interventions, step-limit exits and
  repeated-format exits (separately and together), pass@k, behaviour after a trigger (from the
  trajectories);
- heterogeneity (exploratory): effects by the task's control-arm waste tercile;
- parse-error rule (decisions 2026-12-21): the primary effects again per rule (old rows have no
  parse_policy), server parse errors per arm (new rule) and dropped attempts per arm (old rule,
  infra_errors.jsonl), each with a two-sided binomial test;
- data checks: jobs per task, duplicates, unpaired tasks, errors.
Only tasks with at least one finished run in both arms enter the comparison.

Writes <out_dir>/analysis.json and <out_dir>/summary.md (short, meant to be pasted back).

Usage: python scripts/analyze_experiment.py runs/exp1 [results/exp1]   (on the pod: .venv/bin/python)
"""
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import binomtest

MARGIN = 0.04
N_BOOT, SEED = 2000, 0
TRIGGERS = {"exact_repeat": {"exact_repeat"}, "redundant_view": {"redundant_view", "redundant_view_pf"},
            "repeated_error": {"repeated_error"}}  # trigger -> flags that count as "the same waste again"
CONTROL_FLAG = {"exact_repeat": "exact_repeat", "redundant_view": "redundant_view_pf", "repeated_error": "repeated_error"}
PARSE_MARKERS = ("does not match the expected", "peg-native")


def load(run_dir: Path) -> tuple[pd.DataFrame, dict]:
    rows = []
    for ln in (run_dir / "results.jsonl").read_text().splitlines():
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            pass
    df = pd.DataFrame(rows)
    checks = dict(rows=len(df), duplicates=int(df.duplicated(["task", "arm", "run"]).sum()))
    df = df.drop_duplicates(["task", "arm", "run"], keep="first")
    if "parse_policy" not in df:
        df["parse_policy"] = np.nan
    df["parse_policy"] = df.parse_policy.fillna("resample_then_drop")
    if "n_server_parse_errors" not in df:
        df["n_server_parse_errors"] = np.nan
    df["tokens"] = df.prompt_tokens + df.completion_tokens
    df["step_limit_exit"] = df.exit_status.isin(["LimitsExceeded", "TimeExceeded"])
    df["format_exit"] = df.exit_status.eq("RepeatedFormatError")
    df["limit_exit"] = df.step_limit_exit | df.format_exit
    df["infra_error"] = df.error.fillna("").str.startswith(("RuntimeError", "docker", "container"))
    checks.update(exit_status=df.exit_status.fillna("").value_counts().to_dict(),
                  rows_removed_as_infra_error=int(df.infra_error.sum()),
                  jobs_per_task=df.groupby("task").size().value_counts().sort_index().to_dict(),
                  tokens_zero=int((df.tokens == 0).sum()))
    return df, checks


def effects(df: pd.DataFrame, n_boot=N_BOOT) -> dict | None:
    both = df.groupby("task").arm.nunique()
    df = df[df.task.isin(both[both == 2].index) & ~df.infra_error]
    if df.empty:
        return None
    per = df.groupby(["task", "arm"]).agg(resolved=("resolved", "mean"), tokens=("tokens", "mean"), steps=("n_steps", "mean"),
                                          wasted=("n_wasted", "mean"), intervened=("n_intervened", "mean"),
                                          step_limit_exit=("step_limit_exit", "mean"), format_exit=("format_exit", "mean"),
                                          limit_exit=("limit_exit", "mean"), solved_any=("resolved", "max")).unstack("arm")
    tasks = per.index.values
    rng = np.random.default_rng(SEED)

    def stats(ix):
        p = per.loc[ix]
        c, i = (lambda k: p[(k, "control")]), (lambda k: p[(k, "intervene")])
        out = dict(token_ratio=i("tokens").mean() / c("tokens").mean(), resolved_diff=i("resolved").mean() - c("resolved").mean())
        for k in ("steps", "wasted", "intervened", "step_limit_exit", "format_exit", "limit_exit"):
            out[f"{k}_diff"] = i(k).mean() - c(k).mean()
        out["pass_at_k_diff"] = i("solved_any").mean() - c("solved_any").mean()
        return out

    point = stats(tasks)
    boots = pd.DataFrame([stats(rng.choice(tasks, len(tasks))) for _ in range(n_boot)])
    ci = {k: [float(boots[k].quantile(0.025)), float(boots[k].quantile(0.975))] for k in point}
    arms = df.groupby("arm").agg(runs=("run", "size"), resolved=("resolved", "mean"), tokens=("tokens", "mean"),
                                 steps=("n_steps", "mean"), wasted=("n_wasted", "mean"), intervened=("n_intervened", "mean"),
                                 step_limit_exit=("step_limit_exit", "mean"), format_exit=("format_exit", "mean")).round(4)
    return dict(tasks=len(tasks), runs=len(df), arms=arms.to_dict("index"),
                effects={k: dict(estimate=round(float(v), 4), ci95=[round(x, 4) for x in ci[k]]) for k, v in point.items()},
                cost_saving_claimed=bool(ci["token_ratio"][1] < 1), non_inferior=bool(ci["resolved_diff"][0] > -MARGIN))


def after_trigger(run_dir: Path, df: pd.DataFrame) -> dict:
    """Share of trigger steps followed by the same waste type within the next 3 steps.
    Intervene: steps where that intervention fired. Control: steps carrying the trigger's flag
    (for redundant_view the per-file flag; the 80%-overlap condition is not in the logs, so control
    events are a superset)."""
    hit = {(a, k): [0, 0] for a in ("control", "intervene") for k in TRIGGERS}
    missing = 0
    for r in df.itertuples():
        f = run_dir / "trajs" / r.task / f"{r.arm}-{r.run}.traj.json"
        try:
            msgs = json.loads(f.read_text())["messages"]
        except Exception:  # noqa: BLE001
            missing += 1
            continue
        steps = [m["extra"]["drw"] for m in msgs if (m.get("extra") or {}).get("drw")]
        for j, s in enumerate(steps):
            for k, same in TRIGGERS.items():
                fired = s.get("intervention") == k if r.arm == "intervene" else CONTROL_FLAG[k] in s["flags"]
                if fired:
                    nxt = steps[j + 1:j + 4]
                    hit[(r.arm, k)][0] += 1
                    hit[(r.arm, k)][1] += any(same & set(n["flags"]) for n in nxt)
    out = {k: {a: dict(events=hit[(a, k)][0], same_waste_within_3=round(hit[(a, k)][1] / hit[(a, k)][0], 4) if hit[(a, k)][0] else None)
               for a in ("control", "intervene")} for k in TRIGGERS}
    out["trajectories_missing"] = missing
    return out


def heterogeneity(df: pd.DataFrame) -> dict:
    ctl = df[df.arm == "control"].groupby("task").n_wasted.mean()
    if len(ctl) < 3:
        return {"skipped": f"only {len(ctl)} task(s)"}
    terc = pd.qcut(ctl.rank(method="first"), 3, labels=["low", "mid", "high"])
    out = {}
    for t in ("low", "mid", "high"):
        e = effects(df[df.task.isin(terc[terc == t].index)], n_boot=500)
        out[t] = e and dict(tasks=e["tasks"], token_ratio=e["effects"]["token_ratio"], resolved_diff=e["effects"]["resolved_diff"])
    return out


def binom(a: int, b: int) -> dict:
    return dict(intervene=a, control=b, p_two_sided=round(float(binomtest(a, a + b).pvalue), 4) if a + b else None)


def parse_errors(run_dir: Path, df: pd.DataFrame) -> dict:
    new = df[df.parse_policy == "in_run_format_error"]
    by = new.groupby("arm").n_server_parse_errors.sum()
    runs_with = new[new.n_server_parse_errors > 0].groupby("arm").size()
    dropped = Counter()
    f = run_dir / "infra_errors.jsonl"
    if f.exists():
        for ln in f.read_text().splitlines():
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if any(m in r.get("error", "") for m in PARSE_MARKERS):
                dropped[r["arm"]] += 1
    return dict(rows_per_rule=df.groupby(["parse_policy", "arm"]).size().unstack(fill_value=0).to_dict("index"),
                new_rule_parse_errors=binom(int(by.get("intervene", 0)), int(by.get("control", 0))),
                new_rule_runs_with_parse_error=binom(int(runs_with.get("intervene", 0)), int(runs_with.get("control", 0))),
                old_rule_dropped_attempts=binom(dropped["intervene"], dropped["control"]))


def fmt(e: dict, k: str, pct=False) -> str:
    v, (lo, hi) = e["effects"][k]["estimate"], e["effects"][k]["ci95"]
    return f"{100 * v:+.1f} pts [{100 * lo:+.1f}, {100 * hi:+.1f}]" if pct else f"{v:.3f} [{lo:.3f}, {hi:.3f}]"


def summary_md(res: dict) -> str:
    m, L = res["main"], []
    L += [f"# Experiment 1 analysis ({res['run_dir']})", "",
          f"Tasks paired: {m['tasks']}; runs: {m['runs']}; rows read: {res['checks']['rows']}, duplicates {res['checks']['duplicates']}, "
          f"removed as infra error {res['checks']['rows_removed_as_infra_error']}; jobs per task {res['checks']['jobs_per_task']}.", "",
          "| Outcome (intervene vs control) | Estimate [95% CI] |", "|---|---|",
          f"| Token ratio (primary cost) | {fmt(m, 'token_ratio')} |",
          f"| Resolve rate diff (primary safety, margin -4 pts) | {fmt(m, 'resolved_diff', True)} |"]
    for k, lab, pct in [("steps_diff", "Steps per run", False), ("wasted_diff", "Wasted steps per run", False),
                        ("intervened_diff", "Interventions per run", False), ("step_limit_exit_diff", "Step-limit exits", True),
                        ("format_exit_diff", "Repeated-format exits", True), ("pass_at_k_diff", "pass@k", True)]:
        L.append(f"| {lab} | {fmt(m, k, pct)} |")
    L += ["", f"**Cost saving claimed:** {m['cost_saving_claimed']}. **Non-inferior:** {m['non_inferior']}.", "",
          "Per arm: " + "; ".join(f"{a}: " + ", ".join(f"{k} {v}" for k, v in d.items()) for a, d in m["arms"].items()), "",
          "## Per parse-error rule"]
    for pol, e in res["by_parse_policy"].items():
        L.append(f"- {pol}: " + ("no paired tasks" if not e else
                 f"{e['tasks']} tasks, token ratio {fmt(e, 'token_ratio')}, resolve diff {fmt(e, 'resolved_diff', True)}"))
    p = res["parse_errors"]
    L += [f"- rows per rule: {p['rows_per_rule']}",
          f"- new rule, server parse errors (intervene/control, p): {p['new_rule_parse_errors']}",
          f"- new rule, runs with any: {p['new_rule_runs_with_parse_error']}",
          f"- old rule, dropped attempts: {p['old_rule_dropped_attempts']}", "", "## Behaviour after a trigger (same waste within 3 steps)"]
    for k, d in res["after_trigger"].items():
        if k != "trajectories_missing":
            L.append(f"- {k}: control {d['control']}, intervene {d['intervene']}")
    L += [f"- trajectories missing: {res['after_trigger']['trajectories_missing']}", "", "## Heterogeneity (exploratory, control-waste tercile)"]
    for t, d in res["heterogeneity"].items():
        L.append(f"- {t}: {d}")
    L += ["", f"Exit statuses: {res['checks']['exit_status']}; rows with 0 tokens: {res['checks']['tokens_zero']}"]
    return "\n".join(L) + "\n"


def main(run_dir, out_dir=None):
    run_dir = Path(run_dir)
    df, checks = load(run_dir)
    res = dict(run_dir=str(run_dir), margin=MARGIN, checks=checks, main=effects(df))
    res["by_parse_policy"] = {p: effects(df[df.parse_policy == p]) for p in sorted(df.parse_policy.unique())}
    res["parse_errors"] = parse_errors(run_dir, df)
    res["after_trigger"] = after_trigger(run_dir, df[~df.infra_error])
    res["heterogeneity"] = heterogeneity(df[~df.infra_error])
    md = summary_md(res)
    print(md)
    if out_dir:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "analysis.json").write_text(json.dumps(res, indent=1, default=str))
        (out / "summary.md").write_text(md)
        print(f"wrote {out / 'analysis.json'} and {out / 'summary.md'}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
