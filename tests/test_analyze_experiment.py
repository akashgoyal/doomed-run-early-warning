"""analyze_experiment.py on a synthetic run folder with the real file layout (results, trajs, infra errors)."""
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import analyze_experiment as ae  # noqa: E402


def make_run(d: Path, n_tasks=12, runs=5):
    rnd = random.Random(0)
    rows = []
    for t in range(n_tasks):
        task = f"repo__t-{t}"
        old = t < 5  # first tasks under the old rule (no parse fields), as in runs/exp1
        for arm in ("control", "intervene"):
            for r in range(runs):
                steps = []
                for i in range(rnd.randint(5, 30)):
                    flags = [f for f, p in (("exact_repeat", .1), ("redundant_view_pf", .15), ("repeated_error", .05)) if rnd.random() < p]
                    kind = None
                    if arm == "intervene" and flags:
                        kind = {"redundant_view_pf": "redundant_view"}.get(flags[0], flags[0])
                    steps.append(dict(step=i, flags=flags, intervention=kind, true_chars=100, shown_chars=60 if kind else 100))
                msgs = [{"role": "system"}, {"role": "user"}]
                for s in steps:
                    msgs += [{"role": "assistant"}, {"role": "user", "extra": {"drw": s}}]
                p = d / "trajs" / task / f"{arm}-{r}.traj.json"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(json.dumps({"messages": msgs}))
                tok = 1000 * len(steps) * (0.9 if arm == "intervene" else 1.0)
                row = dict(task=task, arm=arm, run=r, seed=t * 10 + r, resolved=rnd.random() < 0.3,
                           exit_status=rnd.choice(["Submitted"] * 6 + ["LimitsExceeded", "RepeatedFormatError"]), error="",
                           n_calls=len(steps) + 1, n_steps=len(steps), n_wasted=sum(bool(s["flags"]) for s in steps),
                           n_intervened=sum(bool(s["intervention"]) for s in steps), prompt_tokens=int(tok), completion_tokens=100)
                if not old:
                    row.update(parse_policy="in_run_format_error", n_server_parse_errors=rnd.choice([0, 0, 1, 2]))
                rows.append(row)
    rows.append(rows[0])  # a duplicate line
    (d / "results.jsonl").write_text("".join(json.dumps(x) + "\n" for x in rows) + '{"cut-off')
    (d / "infra_errors.jsonl").write_text(
        json.dumps(dict(task="repo__t-0", arm="intervene", run=1, error="InternalServerError: ... does not match the expected peg-native format")) + "\n"
        + json.dumps(dict(task="repo__t-1", arm="control", run=2, error="APIConnectionError: refused")) + "\n")


def test_analysis_end_to_end(tmp_path):
    make_run(tmp_path / "run")
    ae.main(tmp_path / "run", tmp_path / "out")
    res = json.loads((tmp_path / "out" / "analysis.json").read_text())
    md = (tmp_path / "out" / "summary.md").read_text()
    assert res["checks"]["duplicates"] == 1 and res["main"]["tasks"] == 12 and res["main"]["runs"] == 120
    assert 0.85 < res["main"]["effects"]["token_ratio"]["estimate"] < 0.95  # built-in 10% saving, random step counts
    assert set(res["by_parse_policy"]) == {"resample_then_drop", "in_run_format_error"}
    assert res["by_parse_policy"]["resample_then_drop"]["tasks"] == 5
    assert res["parse_errors"]["old_rule_dropped_attempts"]["intervene"] == 1
    assert res["parse_errors"]["old_rule_dropped_attempts"]["control"] == 0  # the connection error is not a parse error
    at = res["after_trigger"]
    assert at["trajectories_missing"] == 0 and at["exact_repeat"]["intervene"]["events"] > 0 and at["exact_repeat"]["control"]["events"] > 0
    assert set(res["heterogeneity"]) == {"low", "mid", "high"}
    assert "Token ratio (primary cost)" in md and "Per parse-error rule" in md


def test_sensitivity(tmp_path):
    import analyze_sensitivity as asens
    make_run(tmp_path / "main")
    make_run(tmp_path / "sens")
    res_f = tmp_path / "sens" / "results.jsonl"
    rows = [json.loads(ln) for ln in res_f.read_text().splitlines() if ln.startswith("{") and ln.endswith("}")]
    keep = [dict(r, parse_policy="in_run_format_error", n_server_parse_errors=0) for r in rows if int(r["task"].split("-")[-1]) < 5]
    res_f.write_text("".join(json.dumps(r) + "\n" for r in keep[:-1]))  # last job missing: a part-finished rerun
    (tmp_path / "sens" / "infra_errors.jsonl").unlink()
    asens.main(tmp_path / "main", tmp_path / "sens", tmp_path / "out")
    res = json.loads((tmp_path / "out" / "analysis.json").read_text())
    assert res["old_rule_tasks"] == 5 and res["dropped_pairs"] == 1 and res["dropped_pairs_missing_in_rerun"] == []
    assert res["B_old_tasks_replaced"]["tasks"] == 12 and res["C_rerun_alone"]["tasks"] == 5
    assert set(res["conclusions_unchanged"]) == {"cost_saving_claimed", "non_inferior"}
    assert "A: dropped pairs replaced" in (tmp_path / "out" / "summary.md").read_text()
