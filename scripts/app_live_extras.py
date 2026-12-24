"""Extra numbers from the live runs for the application paper (docs/application_track_plan.md, A6).

Fixed before it is run. Reads <run_dir>/results.jsonl and trajs/ (runs/exp1, runs/exp1_sens,
runs/exp1b, ...) and prints a short summary meant to be photographed back:

1. **Wasted tokens.** Exact per-call usage is in the trajectories. A call's tokens (input + output)
   are wasted ("direct", as in scripts/wasted_tokens.py) if an action it produced is flagged waste
   (any flag but the per-file re-read variant alone, the rule run_experiment.py uses for n_wasted).
   Per arm: pooled wasted share of tokens and mean per-run share; per detector the share of tokens.
   Intervene minus control in wasted tokens per run, task-cluster bootstrap (2,000, seed 0).
2. **The live run-level check (control arm only: one agent, fixed infrastructure).** Within-task
   AUROC of the waste rate (and of the wasted-token share) for failure, over tasks with both a
   resolved and a failed attempt (Mann-Whitney, ties 1/2, pooled over tasks, task bootstrap).
3. **Task vs run share (control arm).** One-way random-effects ANOVA over tasks, for the
   rank-transformed waste rate and for pass/fail: the task share and the run (residual) share.

Usage: python scripts/app_live_extras.py runs/exp1 [out_dir]     (writes <out_dir>/live_extras.{json,md})
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

N_BOOT, SEED = 2000, 0
DETECTORS = ["format_error", "exact_repeat", "repeated_error", "redundant_view", "timeout", "output_overflow"]


def is_waste(flags) -> bool:
    return bool(flags) and list(flags) != ["redundant_view_pf"]


def run_tokens(path: Path) -> dict | None:
    """Exact tokens of a run, and those of calls whose actions were flagged."""
    try:
        msgs = json.loads(path.read_text())["messages"]
    except Exception:  # noqa: BLE001
        return None
    total, total_asst, n_fe_calls, wasted, by_det = 0, 0, 0, 0, defaultdict(int)
    wasted_nofe, n_waste_nofe = 0, 0
    cur, cur_flags = 0, set()

    def close():
        nonlocal wasted, wasted_nofe
        if cur and cur_flags - {"format_error"}:
            wasted_nofe += cur
        if cur and cur_flags:
            wasted += cur
            for d in cur_flags:
                by_det[d] += cur

    for m in msgs:
        resp = (m.get("extra") or {}).get("response")
        if m.get("role") == "assistant" or isinstance(resp, dict) or (m.get("extra") or {}).get("interrupt_type") == "FormatError":
            # a call: assistant replies, and model-format errors, whose usage mini-SWE-agent keeps on
            # the feedback message (the reply itself is not added). Server-side parse errors are calls
            # with no usage recorded (0 tokens), so their flag is not charged to the previous call.
            close()
            u = (resp or {}).get("usage") or {} if isinstance(resp, dict) else {}
            cur = (u.get("prompt_tokens") or 0) + (u.get("completion_tokens") or 0)
            total += cur
            if m.get("role") == "assistant":
                total_asst += cur
            else:
                n_fe_calls += 1
            cur_flags = set()
        d = (m.get("extra") or {}).get("drw")
        if d and is_waste(d.get("flags")):
            cur_flags |= {f for f in d["flags"] if f in DETECTORS}
            n_waste_nofe += bool({f for f in d["flags"] if f in DETECTORS} - {"format_error"})
    close()
    return dict(tok_total=total, tok_assistant_only=total_asst, n_format_error_calls=n_fe_calls, tok_wasted=wasted,
                tok_wasted_nofe=wasted_nofe, n_waste_nofe=n_waste_nofe, **{f"tok_{k}": by_det[k] for k in DETECTORS})


def within_auc(df: pd.DataFrame, col: str, rng) -> dict:
    rows = []
    for t, g in df.groupby("task"):
        f, s = g[g.failed == 1][col].values, g[g.failed == 0][col].values
        if len(f) and len(s):
            u = (f[:, None] > s[None, :]).sum() + 0.5 * (f[:, None] == s[None, :]).sum()
            rows.append((u, len(f) * len(s)))
    if not rows:
        return dict(mixed_tasks=0)
    t = np.array(rows, float)
    idx = rng.integers(0, len(t), (N_BOOT, len(t)))
    bs = t[idx, 0].sum(1) / t[idx, 1].sum(1)
    return dict(mixed_tasks=len(t), auroc=round(t[:, 0].sum() / t[:, 1].sum(), 3),
                ci95=[round(float(np.quantile(bs, q)), 3) for q in (0.025, 0.975)])


def task_share(df: pd.DataFrame, col: str) -> dict:
    g = df.groupby("task")[col]
    n = g.size().mean()
    k = g.ngroups
    grand = df[col].mean()
    msb = (g.size() * (g.mean() - grand) ** 2).sum() / max(k - 1, 1)
    msw = ((df[col] - g.transform("mean")) ** 2).sum() / max(len(df) - k, 1)
    st = max((msb - msw) / n, 0.0)
    tot = st + msw
    return dict(task=round(st / tot, 3) if tot else None, run=round(msw / tot, 3) if tot else None)


def boot_diff(df: pd.DataFrame, col: str, rng) -> dict:
    per = df.groupby(["task", "arm"])[col].mean().unstack("arm").dropna()
    if not {"control", "intervene"} <= set(per.columns):
        return {}
    d = (per.intervene - per.control).values
    idx = rng.integers(0, len(d), (N_BOOT, len(d)))
    bs = d[idx].mean(1)
    return dict(estimate=round(float(d.mean()), 1), ci95=[round(float(np.quantile(bs, q)), 1) for q in (0.025, 0.975)])


def posthoc(c: pd.DataFrame, rng) -> dict:
    c = c.copy()
    c["waste_rate_nofe"] = c.n_waste_nofe / c.n_steps.clip(lower=1)
    c["tok_share_nofe"] = c.tok_wasted_nofe / c.tok_total.replace(0, np.nan)
    c["format_flag_rate"] = (c.n_wasted - c.n_waste_nofe).clip(lower=0) / c.n_steps.clip(lower=1)
    sub = c[c.exit_status == "Submitted"]
    out = dict(format_exit_share_of_failures=round(float((c[c.failed == 1].exit_status == "RepeatedFormatError").mean()), 3),
               all_runs_waste_without_format_errors=within_auc(c, "waste_rate_nofe", rng),
               all_runs_wasted_token_share_without_format_errors=within_auc(c, "tok_share_nofe", rng),
               all_runs_format_flag_rate=within_auc(c, "format_flag_rate", rng),
               submitted_runs_waste_rate=within_auc(sub, "waste_rate", rng),
               submitted_runs_wasted_token_share=within_auc(sub, "tok_share", rng),
               submitted_runs_waste_without_format_errors=within_auc(sub, "waste_rate_nofe", rng),
               submitted_runs_log_steps=within_auc(sub.assign(ls=np.log1p(sub.n_steps)), "ls", rng))
    return out


def ratio(df: pd.DataFrame, col: str, rng) -> dict:
    per = df.groupby(["task", "arm"])[col].mean().unstack("arm").dropna()
    if not {"control", "intervene"} <= set(per.columns):
        return {}
    c, i = per.control.values, per.intervene.values
    idx = rng.integers(0, len(c), (N_BOOT, len(c)))
    bs = i[idx].mean(1) / c[idx].mean(1)
    return dict(estimate=round(float(i.mean() / c.mean()), 3), ci95=[round(float(np.quantile(bs, q)), 3) for q in (0.025, 0.975)])


def main(run_dir, out_dir=None):
    run_dir = Path(run_dir)
    rows = []
    for ln in (run_dir / "results.jsonl").read_text().splitlines():
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:  # a line cut by a stop; analyze_experiment.py skips them too
            pass
    df = pd.DataFrame(rows).drop_duplicates(["task", "arm", "run"])
    df = df[~df.error.fillna("").str.startswith(("RuntimeError", "docker", "container"))]
    tok = [run_tokens(run_dir / "trajs" / r.task / f"{r.arm}-{r.run}.traj.json") for r in df.itertuples()]
    missing = sum(t is None for t in tok)
    df = pd.concat([df.reset_index(drop=True), pd.DataFrame([t or {} for t in tok])], axis=1).dropna(subset=["tok_total"])
    df["waste_rate"] = df.n_wasted / df.n_steps.clip(lower=1)
    df["tok_share"] = df.tok_wasted / df.tok_total.replace(0, np.nan)
    df["failed"] = (~df.resolved.astype(bool)).astype(int)
    rng = np.random.default_rng(SEED)
    res = dict(run_dir=str(run_dir), runs=len(df), trajectories_missing=missing, arms={})
    for a, g in df.groupby("arm"):
        res["arms"][a] = dict(runs=len(g), tokens_per_run=round(g.tok_total.mean()), wasted_tokens_per_run=round(g.tok_wasted.mean()),
                              pooled_wasted_share=round(g.tok_wasted.sum() / g.tok_total.sum(), 4),
                              mean_run_wasted_share=round(g.tok_share.mean(), 4),
                              by_detector_share={k: round(g[f"tok_{k}"].sum() / g.tok_total.sum(), 4) for k in DETECTORS})
    res["wasted_tokens_per_run_diff"] = boot_diff(df, "tok_wasted", rng)
    # the runner's token totals (results.jsonl) sum assistant messages only, so calls that ended in a
    # model-format error are missing from them; the primary token ratio again with those calls included
    res["token_check"] = dict(runner_total_equals_assistant_only=float(np.mean(np.isclose(df.prompt_tokens + df.completion_tokens, df.tok_assistant_only))),
                              format_error_calls_per_run={a: round(g.n_format_error_calls.mean(), 2) for a, g in df.groupby("arm")},
                              share_of_tokens_in_format_error_calls=round(1 - df.tok_assistant_only.sum() / df.tok_total.sum(), 4),
                              token_ratio_all_calls=ratio(df, "tok_total", rng), token_ratio_assistant_only=ratio(df, "tok_assistant_only", rng))
    c = df[df.arm == "control"].copy()
    c["waste_rank"] = c.waste_rate.rank(pct=True)
    res["control_within_task_auroc"] = dict(waste_rate=within_auc(c, "waste_rate", rng),
                                            wasted_token_share=within_auc(c, "tok_share", rng),
                                            log_steps=within_auc(c.assign(ls=np.log1p(c.n_steps)), "ls", rng))
    res["posthoc"] = posthoc(c, rng)
    res["control_task_vs_run"] = dict(waste_rate_rank=task_share(c, "waste_rank"), resolved=task_share(c.assign(r=c.resolved.astype(float)), "r"))
    j = lambda x: json.dumps(x, default=float)  # noqa: E731
    L = [f"# Live extras ({run_dir}): {len(df)} runs, trajectories missing {missing}", ""]
    for a, d in res["arms"].items():
        L.append(f"- {a}: {d['runs']} runs, tokens/run {d['tokens_per_run']:,}, wasted/run {d['wasted_tokens_per_run']:,}, "
                 f"pooled share {d['pooled_wasted_share']}, mean run share {d['mean_run_wasted_share']}")
        L.append(f"  by detector: {j(d['by_detector_share'])}")
    L += [f"- token check: {j(res['token_check'])}",
          f"- wasted tokens per run, intervene - control: {j(res['wasted_tokens_per_run_diff'])}",
          f"- control, within-task AUROC for failure: {j(res['control_within_task_auroc'])}",
          f"- control, task vs run share: {j(res['control_task_vs_run'])}"]
    md = "\n".join(L) + "\n"
    ph = (f"# Post hoc (added 2026-12-24 after seeing the A6 output; exploratory): {run_dir}\n\n"
          f"Control arm, within-task AUROC for failure. Runs ending in RepeatedFormatError are failures by\n"
          f"construction (no submission) and carry many format-error flags.\n\n"
          + "\n".join(f"- {k}: {j(v)}" for k, v in res["posthoc"].items()) + "\n")
    print(ph)
    print(md)
    if out_dir:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "live_extras.json").write_text(json.dumps(res, indent=1, default=str))
        (out / "live_extras.md").write_text(md)
        (out / "live_extras_posthoc.md").write_text(ph)


if __name__ == "__main__":
    main(*sys.argv[1:])
