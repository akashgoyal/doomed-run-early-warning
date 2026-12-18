# Sample inputs for the waste tool

One file per input format `drw-waste` reads. Five are real benchmark runs and two are
hand-written. With each comes the tool's output in `expected/`, so you can run any feature and
compare. All commands run from the repository root, after `uv sync`.

## The samples

| File | Format | Source | Steps | Wasted | What it shows |
|---|---|---|---|---|---|
| `mini_swe_agent/django__django-13343.traj.json` | mini-SWE-agent chat log (`mini`) | SWE-bench Verified, claude-sonnet-4, resolved | 17 | 4 | 2 rejected replies (format_error), 2 re-reads of code just shown (redundant_view) |
| `harbor/largest-eigenval__ThpYCci/` | Harbor ATIF, tool calls (`atif`) | Terminal-Bench 2.0, Deep-Agents harness, GPT-5.2-Codex, resolved | 15 | 3 | Re-reading two files (redundant_view); re-running the eval with no edit (exact_repeat) |
| `harbor/qemu-startup__usEkgFr/` | Harbor ATIF, Terminus-2 keystrokes (`atif`) | Terminal-Bench 2.0, Terminus-2, GPT-OSS-20B, not resolved | 12 | 4 | A hung terminal: the same qemu start command times out 4 more times (timeout) |
| `harbor/custom-memory-heap-crash__6p9omz8/` | Harbor ATIF, Terminus-2 keystrokes (`atif`) | Terminal-Bench 2.0, Terminus-2, MiniMax-M2.5, resolved | 19 | 2 | A malformed reply (format_error); the same failing command again (repeated_error) |
| `openhands/aws__sagemaker-python-sdk-4165.json` | OpenAI-style messages with tool calls (`openhands`) | Nebius OpenHands corpus (SWE-rebench task), not resolved | 34 | 5 | Three identical re-runs in a row (exact_repeat), a re-read, and a bad tool call |
| `generic_runs.json` | generic, `{"runs": [...]}` | hand-written: how to log runs from your own agent | 11 | 3 | repeated_error, timeout, format_error, plus the `rerun_unchanged` hint; an install between two runs correctly resets "nothing changed" |
| `generic_runs.jsonl` | generic, one run per line | hand-written | 8 + 2 | 3 | The smallest possible input |

Harbor trials keep their layout (`<trial>/agent/trajectory.json` next to `<trial>/result.json`), so the
tool can read the pass/fail outcome from `result.json`. The OpenHands sample was converted from
the corpus parquet into a JSON file (`{"run_id", "resolved", "messages": [...]}`) with nothing
else changed.

## Try each feature

```bash
# 1. everything at once: auto-detects each file's format, prints a summary, writes CSV/JSON + HTML pages
uv run drw-waste examples --html --out /tmp/waste_report
open /tmp/waste_report/html/qemu-startup__usEkgFr.html        # or xdg-open / your browser

# 2. one file, each format
uv run drw-waste examples/mini_swe_agent/django__django-13343.traj.json --out /tmp/r1
uv run drw-waste examples/harbor/largest-eigenval__ThpYCci/agent/trajectory.json --out /tmp/r2
uv run drw-waste examples/openhands/aws__sagemaker-python-sdk-4165.json --out /tmp/r3
uv run drw-waste examples/generic_runs.json --out /tmp/r4

# 3. force the parser instead of auto-detection
uv run drw-waste examples/harbor --format atif --out /tmp/r5

# 4. every step (not only wasted ones) in steps.csv
uv run drw-waste examples/generic_runs.json --all-steps --out /tmp/r6

# 5. compare your output with the committed one
uv run python tests/test_examples.py            # prints "all outputs match examples/expected"
```

From Python:

```python
from drw.analyze import analyze_file
from drw.report_html import render_run

r = analyze_file("examples/harbor/qemu-startup__usEkgFr/agent/trajectory.json", keep_text=True)[0]
print(r["summary"])                      # n_steps 12, n_wasted 4, waste_rate 0.33, n_timeout 4, resolved False
for s in r["steps"]:
    if s["wasted"]:
        print(s["step"], s["rule"], "|", s["why"])
open("/tmp/qemu.html", "w").write(render_run(r))
```

## Expected output (`expected/`)

Running `uv run drw-waste examples --html --out examples/expected` gives:
- `runs.csv`: per run, the steps, wasted steps, waste rate, wasted share of output and estimated
  cost, counts by rule, and the outcome;
- `steps.csv`: each wasted step with its rule, `evidence_steps` (the earlier step that makes it
  waste) and `why`;
- `summary.json`: totals for the batch;
- `html/`: one page per run.

Printed summary for the whole folder:

```
runs: 8   steps: 118   wasted steps: 24 (20.3%)   runs with any waste: 7
by rule: format_error 6, exact_repeat 6, repeated_error 2, redundant_view 5, timeout 5
```

These samples were picked because they contain waste, so their rates are far above typical
benchmark rates (2–11% of steps; `docs/BRIEF.md` §5.5). After a change to the rules, regenerate
with `uv run python tests/test_examples.py --update`.

## Sources and licences

- **SWE-bench Verified:** mini-SWE-agent leaderboard trajectories (SWE-bench/experiments, public
  S3 bucket).
- **Terminal-Bench 2.0:** HF `harborframework/terminal-bench-2-leaderboard`.
- **OpenHands:** HF `nebius/SWE-rebench-openhands-trajectories`, CC BY 4.0 (Nebius).
- The two `generic_runs.*` files were written for this repository.

Check each source's terms before redistributing these files outside this repository.
