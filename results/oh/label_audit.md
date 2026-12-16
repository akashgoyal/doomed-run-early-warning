# OpenHands corpus (nebius/SWE-rebench-openhands-trajectories): detector spot-check

Converter: `src/drw/openhands.py`. The sample is `label_audit_sample.txt`: 36 flags, 6 per
detector, from one random row group (seed 3). It was made with `scripts/sample_oh_audit.py` and
shows each flagged step with the 4 steps before it. The labeller was Claude, as in the other
audits; there has been no human pass yet.

| Detector | Waste | Not waste | Unsure | Notes |
|---|---|---|---|---|
| format_error | 6/6 | 0 | 0 | All six are `view_range` calls rejected by the editor (range past the end of the file). The call returned only an error. |
| exact_repeat | 6/6 | 0 | 0 | Re-viewing the same range with no edit in between (2); viewing an unchanged task list again; repeating a `str_replace` that had just failed; sending C-c twice; re-running the same test with no change (borderline: re-checking). |
| redundant_view | 6/6 | 0 | 0 | Re-reading ranges and grep context already shown since the last edit; for example, widening `grep -A25` to `-A30` on the same function. |
| timeout | 6/6 | 0 | 0 | Three are `help()` calls stuck in the pager (`(END)`); the others are a `pytest tests/` run, a test suite, and a `sqlfluff fix` waiting at an interactive prompt. Each hit the 30 s soft timeout and was killed with C-c. |
| repeated_error | 4/6 | 1 | 1 | Real repeats: the same bash syntax error typed again; the same usage error (pytest exit 4) after changing only `-k`; C-c twice; a re-run that failed the same way. Not waste: two *different* pytest runs that both ended with the same digit-blurred summary line (the signature problem seen in every dataset). Unsure: a variant `python3 -c` probe failing the same way. |
| output_overflow | 6/6 truncated | – | – | Correct mechanically: OpenHands clipped the output (directory trees, a README, verbose pytest runs). Whether a clipped output is waste is a definition question, the same as elsewhere; the `validated` sensitivity variant drops this detector. |

The converter needed no fixes after this round. Waste in this corpus is 5.0% of actions (see
`oh_results.json`). That is below the other single-scaffold sets (7.9–11.8%) and close to the
11 Terminal-Bench harnesses (5.1%). OpenHands has its own stuck-in-loop guard.
