"""Self-contained checks for drw.analyze (no downloaded data needed).

    uv run python tests/test_analyze.py
"""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.analyze import analyze_steps, detect_format  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
VIEW = "\n".join(f"line number {i} of the file" for i in range(20))


def test_rules():
    r = analyze_steps([
        {"cmd": "cat a.py", "output": VIEW, "exit_code": 0},
        {"cmd": "cat a.py", "output": VIEW, "exit_code": 0},                       # exact_repeat
        {"cmd": "python a.py", "output": "Traceback\nNameError: x", "exit_code": 1},
        {"cmd": "python  a.py", "output": "Traceback\nNameError: x", "exit_code": 1},  # same cmd, same error
        {"cmd": None, "format_error": True},                                       # format_error
        {"cmd": "sed -i 's/x/1/' a.py", "output": "", "exit_code": 0},             # edit: resets state
        {"cmd": "cat a.py", "output": VIEW.replace("0", "9"), "exit_code": 0},     # new content: not waste
    ])
    rules = [s["rule"] for s in r["steps"]]
    assert rules == [None, "exact_repeat", None, "exact_repeat", "format_error", None, None], rules
    assert r["summary"]["n_wasted"] == 3 and abs(r["summary"]["waste_rate"] - 3 / 7) < 1e-3


def test_no_waste_after_edit():
    r = analyze_steps([
        {"cmd": "pytest -q", "output": "1 failed", "exit_code": 1},
        {"cmd": "sed -i 's/a/b/' f.py", "output": "", "exit_code": 0},
        {"cmd": "pytest -q", "output": "1 failed", "exit_code": 1},
    ])
    assert r["summary"]["n_wasted"] == 0, r["steps"]


def test_detect():
    assert detect_format({"steps": [{"cmd": "ls", "output": ""}]}) == "generic"
    assert detect_format({"steps": [{"step_id": 1, "source": "user"}]}) == "atif"
    assert detect_format({"messages": [{"role": "user", "content": "x"}], "info": {"mini_version": "1"}}) == "mini"
    assert detect_format([{"role": "assistant", "tool_calls": [{"id": "1"}]}]) == "openhands"


def test_evidence_and_html():
    from drw.report_html import render_run
    r = analyze_steps([{"cmd": "cat a.py", "output": VIEW, "exit_code": 0},
                       {"cmd": "cat a.py", "output": VIEW, "exit_code": 0}], run_id="t", keep_text=True)
    st = r["steps"][1]
    assert st["evidence_steps"] == "0" and "step 0" in st["why"], st
    page = render_run(r)
    assert page.startswith("<!DOCTYPE html>") and "exact repeat" in page and "href='#s0'" in page


def test_cli():
    with tempfile.TemporaryDirectory() as d:
        subprocess.run([sys.executable, "-m", "drw.analyze", os.path.join(ROOT, "examples", "generic_runs.jsonl"),
                        "--out", d], check=True, capture_output=True, env={**os.environ, "PYTHONPATH": os.path.join(ROOT, "src")})
        rep = json.load(open(os.path.join(d, "summary.json")))
        assert rep["n_runs"] == 2 and rep["n_wasted"] == 3, rep


if __name__ == "__main__":
    for name, f in list(globals().items()):
        if name.startswith("test_"):
            f()
            print("ok", name)
