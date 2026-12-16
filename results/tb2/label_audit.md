# Terminal-Bench 2 (Terminus-2) detector spot-check

32 flagged steps, 8 per detector whose Terminus-2 mapping is new (seed 11; sample and context in
`label_audit_sample.txt`). Labeller: Claude (the model running this project), as in the main
audit; a human spot-check is still pending. format_error and output_overflow are read directly
from harness messages and were not re-audited.

Verdict = is the flagged turn wasted effort?

| Detector | Waste | Not waste | Unsure | Notes |
|---|---|---|---|---|
| exact_repeat | 8/8 | 0 | 0 | All are flailing at a stuck terminal: retyping `EOF`/`ENDSCRIPT`/`C-c`/`kill -9 1`/`fg` with identical output |
| redundant_view | 7/8 | 0 | 1 | Re-reading unchanged files (results.json, decrypt.c, validate.py, source ranges). Unsure: #19, a G-code range in a repetitive file |
| timeout (launching turn) | 8/8 | 0 | 0 | A hung or slow command, or a stuck terminal (password/username prompt, QEMU monitor, retry loop, `nc -U`, john), interrupted with C-c |
| repeated_error | 2/8 | 6 | 0 | Mostly iterating attempts that fail the same test (not waste) or a stale error line left on a full-screen capture (#5). Waste: #6 (same IndentationError from broken sed edits), #7 (password-prompt loop) |

Per item: 0 no, 1 no (stale screen tail plus a fresh attempt), 2 no (re-run to see the full
traceback), 3 no, 4 no, 5 no (stale screen), 6 yes, 7 yes; 8–15 yes; 16 yes, 17 yes, 18 yes,
19 unsure, 20 yes, 21 yes, 22 yes, 23 yes; 24–31 yes.

Same pattern as the SWE-rebench audit: repeated_error is the weak detector (there 0/10).
The `validated` sensitivity variant (format_error, exact_repeat, redundant_view, timeout) drops it.
