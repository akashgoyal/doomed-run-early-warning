"""Pre-specified sensitivity analysis for the parse-error rule (docs/decisions.md 2026-12-21, 2026-12-22).

The tasks of Experiment 1 recorded under the old rule (silent resample, then the run dropped) are
rerun, all runs and both arms, under the new rule (a server parse error is a format error in the
run) into a separate folder. The primary analysis (scripts/analyze_experiment.py, same code) is
repeated on:
  A. Experiment 1 with every (task, run) pair that had a dropped attempt replaced, both arms, by the
     rerun (the sensitivity analysis as first pre-specified);
  B. Experiment 1 with every old-rule task replaced by its rerun (all rows under the new rule);
  C. the rerun alone, next to the old-rule rows of the same tasks.
A conclusion is robust only if it holds in the primary analysis and in A and B.

Usage: python scripts/analyze_sensitivity.py runs/exp1 runs/exp1_sens results/exp1_sens
"""
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import analyze_experiment as ae  # noqa: E402


def dropped_pairs(run_dir: Path) -> set:
    out, f = set(), run_dir / "infra_errors.jsonl"
    if f.exists():
        for ln in f.read_text().splitlines():
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if any(m in r.get("error", "") for m in ae.PARSE_MARKERS):
                out.add((r["task"], r["run"]))
    return out


def brief(e):
    if not e:
        return None
    return dict(tasks=e["tasks"], runs=e["runs"], token_ratio=e["effects"]["token_ratio"], resolved_diff=e["effects"]["resolved_diff"],
                wasted_diff=e["effects"]["wasted_diff"], cost_saving_claimed=e["cost_saving_claimed"], non_inferior=e["non_inferior"])


def main(main_dir, sens_dir, out_dir=None):
    main_dir, sens_dir = Path(main_dir), Path(sens_dir)
    m, _ = ae.load(main_dir)
    s, s_checks = ae.load(sens_dir)
    old_tasks = set(m.loc[m.parse_policy == "resample_then_drop", "task"])
    pairs = {p for p in dropped_pairs(main_dir) if p[0] in old_tasks}
    key_m = list(zip(m.task, m.run))
    key_s = list(zip(s.task, s.run))
    a = pd.concat([m[[k not in pairs for k in key_m]], s[[k in pairs for k in key_s]]], ignore_index=True)
    b = pd.concat([m[~m.task.isin(old_tasks)], s[s.task.isin(old_tasks)]], ignore_index=True)
    missing_pairs = sorted(p for p in pairs if p not in set(key_s))
    res = dict(main_dir=str(main_dir), sens_dir=str(sens_dir), old_rule_tasks=len(old_tasks), dropped_pairs=len(pairs),
               dropped_pairs_missing_in_rerun=missing_pairs, rerun_checks=s_checks,
               primary=brief(ae.effects(m)), A_pairs_replaced=brief(ae.effects(a)), B_old_tasks_replaced=brief(ae.effects(b)),
               C_rerun_alone=brief(ae.effects(s[s.task.isin(old_tasks)])), C_old_rows_same_tasks=brief(ae.effects(m[m.task.isin(old_tasks)])),
               rerun_parse_errors=ae.parse_errors(sens_dir, s))
    rob = {k: all(res[x] and res[x][k] == res["primary"][k] for x in ("A_pairs_replaced", "B_old_tasks_replaced"))
           for k in ("cost_saving_claimed", "non_inferior")}
    res["conclusions_unchanged"] = rob

    def line(name, e):
        if not e:
            return f"| {name} | - | - | - | - |"
        t, r, w = e["token_ratio"], e["resolved_diff"], e["wasted_diff"]
        return (f"| {name} | {e['tasks']} | {t['estimate']:.3f} [{t['ci95'][0]:.3f}, {t['ci95'][1]:.3f}] | "
                f"{100 * r['estimate']:+.1f} [{100 * r['ci95'][0]:+.1f}, {100 * r['ci95'][1]:+.1f}] | "
                f"{w['estimate']:+.2f} [{w['ci95'][0]:+.2f}, {w['ci95'][1]:+.2f}] |")
    md = "\n".join([
        "# Experiment 1 sensitivity analysis (parse-error rule)", "",
        f"Old-rule tasks rerun: {len(old_tasks)}; (task, run) pairs with a dropped attempt: {len(pairs)}; "
        f"missing in rerun: {len(missing_pairs)}; rerun rows {s_checks['rows']}, jobs per task {s_checks['jobs_per_task']}.", "",
        "| Dataset | Tasks | Token ratio [95% CI] | Resolve diff, pts [95% CI] | Wasted steps diff [95% CI] |", "|---|---|---|---|---|",
        line("Primary (as recorded)", res["primary"]), line("A: dropped pairs replaced", res["A_pairs_replaced"]),
        line("B: old-rule tasks replaced", res["B_old_tasks_replaced"]), line("C: rerun alone (old-rule tasks)", res["C_rerun_alone"]),
        line("C: old rows, same tasks", res["C_old_rows_same_tasks"]), "",
        "Verdicts (cost saving claimed / non-inferior): " + "; ".join(
            f"{n} {res[k]['cost_saving_claimed']} / {res[k]['non_inferior']}" for n, k in
            (("primary", "primary"), ("A", "A_pairs_replaced"), ("B", "B_old_tasks_replaced")) if res[k]),
        f"Same verdict as the primary in both A and B: {rob}", f"Rerun parse errors: {res['rerun_parse_errors']}", ""])
    print(md)
    if out_dir:
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "analysis.json").write_text(json.dumps(res, indent=1, default=str))
        (out / "summary.md").write_text(md)


if __name__ == "__main__":
    main(*sys.argv[1:4])
