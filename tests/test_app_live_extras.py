"""app_live_extras: tokens per call, format-error calls, waste attribution, within-task AUROC."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import app_live_extras as ax  # noqa: E402


def U(p, c):
    return {"response": {"usage": {"prompt_tokens": p, "completion_tokens": c}}}


def traj(waste_second: bool):
    return [
        {"role": "system", "content": ""}, {"role": "user", "content": ""},
        {"role": "assistant", "content": "a", "extra": U(100, 10)},
        {"role": "user", "content": "o", "extra": {"drw": {"flags": []}}},
        {"role": "assistant", "content": "b", "extra": U(200, 20)},
        {"role": "user", "content": "o", "extra": {"drw": {"flags": ["exact_repeat"] if waste_second else ["redundant_view_pf"]}}},
        # model-format error: usage on the feedback message, flagged format_error
        {"role": "user", "content": "fe", "extra": {"interrupt_type": "FormatError", **U(300, 30), "drw": {"flags": ["format_error"]}}},
        # server parse error: no usage
        {"role": "user", "content": "fe", "extra": {"interrupt_type": "FormatError", "server_parse_error": True, "drw": {"flags": ["format_error"]}}},
        {"role": "assistant", "content": "c", "extra": U(400, 40)},
        {"role": "user", "content": "o", "extra": {"drw": {"flags": []}}},
        {"role": "exit", "content": "", "extra": {}},
    ]


def test_run_tokens(tmp_path):
    f = tmp_path / "t.json"
    f.write_text(json.dumps({"messages": traj(True)}))
    r = ax.run_tokens(f)
    assert r["tok_total"] == 110 + 220 + 330 + 440
    assert r["tok_assistant_only"] == 110 + 220 + 440
    assert r["n_format_error_calls"] == 2
    assert r["tok_wasted"] == 220 + 330  # server parse error call has 0 tokens, not charged to the next/previous call
    assert r["tok_exact_repeat"] == 220 and r["tok_format_error"] == 330
    f.write_text(json.dumps({"messages": traj(False)}))
    assert ax.run_tokens(f)["tok_wasted"] == 330  # per-file re-read flag alone is not waste


def test_main(tmp_path):
    rows = []
    for t in range(4):
        for arm in ("control", "intervene"):
            for r in range(4):
                res = (r == 0)
                d = tmp_path / "trajs" / f"task{t}"
                d.mkdir(parents=True, exist_ok=True)
                (d / f"{arm}-{r}.traj.json").write_text(json.dumps({"messages": traj(not res)}))
                rows.append(dict(task=f"task{t}", arm=arm, run=r, resolved=res, n_steps=4, n_wasted=1 if res else 2,
                                 prompt_tokens=700, completion_tokens=70, error="",
                                 exit_status="Submitted" if res or r == 1 else "RepeatedFormatError"))
    (tmp_path / "results.jsonl").write_text("\n".join(json.dumps(x) for x in rows))
    ax.main(str(tmp_path), str(tmp_path / "out"))
    res = json.loads((tmp_path / "out" / "live_extras.json").read_text())
    a = res["control_within_task_auroc"]["waste_rate"]
    assert a["mixed_tasks"] == 4 and a["auroc"] == 1.0
    assert res["token_check"]["runner_total_equals_assistant_only"] == 1.0
    assert res["token_check"]["token_ratio_all_calls"]["estimate"] == 1.0
    ph = res["posthoc"]
    assert ph["format_exit_share_of_failures"] == round(2 / 3, 3)
    assert ph["submitted_runs_waste_rate"]["mixed_tasks"] == 4  # run 0 resolved, run 1 failed but submitted
