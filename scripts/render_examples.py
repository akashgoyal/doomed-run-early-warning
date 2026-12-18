"""Render real benchmark runs as HTML waste reports (input, parsed steps, findings) into docs/examples/.

    uv run python scripts/render_examples.py
"""
import os
import sys

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
from drw.analyze import analyze_file  # noqa: E402
from drw.report_html import render_run  # noqa: E402

SUB = "20250726_mini-v1.0.0_claude-sonnet-4-20250514"
TB = "data/raw_tb2/submissions/terminal-bench/2.0/Deep-Agents__GPT-5.2-Codex"
EXAMPLES = [
    # (output name, file, benchmark label, outcome lookup)
    ("swebench_django-13343", f"data/raw/{SUB}/trajs/django__django-13343/django__django-13343.traj.json",
     "SWE-bench Verified · mini-SWE-agent · claude-sonnet-4 ·", ("swebench", SUB, "django__django-13343")),
    ("terminalbench_largest-eigenval", None, "Terminal-Bench 2.0 · Deep-Agents harness · GPT-5.2-Codex ·",
     ("tb2h", "largest-eigenval__ThpYCci")),
]


def outcome(key):
    if key[0] == "swebench":
        r = pd.read_parquet("data/runs.parquet", columns=["submission", "instance_id", "resolved"])
        return bool(r[(r.submission == key[1]) & (r.instance_id == key[2])].resolved.iloc[0])
    return None  # Harbor runs: the tool reads the outcome from the trial's result.json


def main(out="docs/examples"):
    os.makedirs(out, exist_ok=True)
    for name, path, label, key in EXAMPLES:
        if path is None:
            path = next(os.path.join(dp, "trajectory.json") for dp, _, fs in os.walk(TB)
                        if dp.endswith(f"{key[1]}/agent") and "trajectory.json" in fs)
        r = analyze_file(path, keep_text=True)[0]
        if outcome(key) is not None:
            r["summary"]["resolved"] = outcome(key)
        r["benchmark"] = label
        with open(os.path.join(out, name + ".html"), "w") as f:
            f.write(render_run(r))
        s = r["summary"]
        print(name, s["n_steps"], "steps,", s["n_wasted"], "wasted, resolved =", s["resolved"])


if __name__ == "__main__":
    main()
