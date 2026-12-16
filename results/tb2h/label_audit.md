# Terminal-Bench 2 other harnesses: detector spot-check

Tool-call harnesses only (the keystroke harnesses Terminus-KIRA and Meta-Harness use the Terminus-2
converter, audited in `results/tb2/label_audit.md`). Labeller: Claude, as in the other audits; no
human pass yet. Samples and context in `label_audit_sample.txt` (three rounds, seeds 5, 8, 21).

## Round 1 (30 flags, 6 per detector), before fixes

| Detector | Waste | Not waste | Unsure | Notes |
|---|---|---|---|---|
| format_error | 6/6 | 0 | 0 | Claude Code `<tool_use_error>` (Edit before Read, binary file), Judy `ToolRuntimeError` (3 of them are harness bugs, but the call still did nothing) |
| exact_repeat | 5/6 | 0 | 1 | TodoWrite no-ops, re-reading an unchanged file, a `make` loop with "no makefile found" hundreds of times. Unsure: an empty poll of a running process |
| redundant_view | 6/6 | 0 | 0 | Re-reading unchanged files and listings |
| timeout | 3/6 | 3 | 0 | Real: killed training runs, a 300 s tool timeout. **Bug:** expired *waits* (Judy `wait_shell_command`, Wecode sub-agent `wait`) matched the timeout pattern |
| repeated_error | 1/6 | 5 | 0 | **Bug:** NexAU appends "Error: Command failed with exit code N" to every failure, so unrelated failures shared a signature |

Both bugs were fixed in `src/drw/tb2_tools.py` (timeouts only on executed commands; NexAU trailer
stripped) and the harness set was rebuilt and re-analysed.

## Round 2 (after fixes)

| Detector | Waste | Not waste | Notes |
|---|---|---|---|
| timeout (seed 8) | 6/6 | 0 | NexAU 4-minute timeout, `timeout 60` exit 124, a background fastText run stopped with TaskStop, Judy commands killed after 60 s, a Wecode run killed after polling |
| repeated_error (seeds 8, 21) | 2/12 | 10 | Waste: the same heredoc syntax error twice, a re-run hitting the same make error. Not waste: iterating attempts that fail the same way, `grep`/`diff` exiting 1 by design, a shared last line from a truncation note |

repeated_error is weak on every dataset (SWE-rebench 0/10, CLIs 3/15, Terminus-2 2/8). The
`validated` sensitivity variant drops it and overflow; the result does not change.
