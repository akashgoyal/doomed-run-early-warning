# Live-run extras (A6, docs/application_track_plan.md)

Produced on the office pod by `scripts/app_live_extras.py`; transcribed from photos.

Reading (2026-12-24):
- **Wasted tokens, live.** gpt-oss-20b on mini-SWE-agent wastes 11.7% of all tokens in the control
  arm (273k of 2.33M per run), within the 7-11% leaderboard range for common scaffolds at its upper
  end. Format errors are the largest part (4.9% of tokens), then re-reads (3.7%). Detector shares
  overlap (a call can carry two flags), so they sum to more than the total.
- **The interventions raised wasted tokens** by 95k per run [55k, 136k] (11.7% -> 15.4%), while
  total tokens rose by only 58k: tokens outside flagged calls fell by about 37k per run.
- **Token check.** Calls ending in a model-format error carry 4.7% of all tokens and were missing
  from the runner's totals. Counting them does not change the primary: token ratio 1.025
  [0.937, 1.121] with all calls vs 1.027 (assistant-only; the interval differs slightly from the
  primary's [0.938, 1.125] because this script's bootstrap draws in a different order).
- **Live within-task AUROC is NOT at chance on its face.** Control arm, 28 mixed tasks: waste rate
  0.606 [0.493, 0.704], wasted-token share 0.627 [0.521, 0.727]; run length 0.532. This is the
  paper's central check on one agent run by us, and it points the other way from the leaderboard
  null (0.505 [0.494, 0.514]). Small sample (28 tasks, mostly 1 resolved vs 4 failed); no
  correction for the three columns. A likely explanation is how runs end: about a quarter of runs
  end in RepeatedFormatError, which is a failure by construction and is reached by accumulating
  format-error flags, the largest waste category here. That is the harness's own exit rule, the
  same "how the run ended" effect Section 4.4b found for full-run monitors. A post-hoc check
  (`live_extras_posthoc.md`, labelled exploratory) tests this: AUROC on submitted runs only and
  with format errors removed. Until it is back, this result stands as a counter-observation and is
  reported as such.
- exp1_sens (26 rerun tasks) has 5 mixed tasks: its AUROCs are uninformative.
- Task vs run share (control, one agent): waste 0.14 task / 0.86 run; pass/fail 0.32 / 0.68.

Post-hoc check (2026-12-24, exploratory, `exp1/live_extras_posthoc.md`):
- **The live excess is format errors.** Format-flag rate alone: 0.704 [0.592, 0.809]. Waste
  without format errors: 0.549 [0.44, 0.658] on all runs, and exactly 0.500 [0.384, 0.61] on runs
  that ended with a submission. Run length on submitted runs: 0.476.
- 27% of failures are RepeatedFormatError exits, which the harness itself triggers after three
  format errors in a row; the rest of the format signal (submitted runs: 0.547 with format errors
  vs 0.500 without) is format errors that did not reach the exit rule.
- Reading: on our own live runs, the waste families an operator would build a monitor on (repeats,
  re-reads, repeated errors, timeouts) carry no within-task signal, as on the leaderboards. Format
  errors are the exception, as already noted for the leaderboard data ("only format errors carry
  some within-model signal", docs/STATUS.md). For this agent they are a real run-level signal,
  mostly the one the harness already acts on. The paper states this exception explicitly instead
  of folding format errors into "waste is at chance".
