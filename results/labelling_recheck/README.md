# Second label pass: full run context, higher reasoning effort (2026-12-17)

**What.** All 413 steps from the two earlier audits (240 in `results/labelling`, 173 in
`results/labelling_cli`) were labelled again. The labellers were 20 Claude subagents (same model
family as the earlier labeller) at a higher reasoning-effort setting.

**How.**
- Each item showed the whole run up to the labelled step (`scripts/build_label_recheck.py`, seed 23).
  The earlier audits showed only a 4-step window plus lookups.
- Detector flags, strata and the earlier labels were hidden.
- The rule (`INSTRUCTIONS.md`) is the one fixed in `docs/decisions.md` (2026-12-15), with the
  not-waste cases spelled out.

This is still a model labeller, not a human.

Scoring: `scripts/score_label_recheck.py`, which writes `scores.json` and `disagreements.md`
(55 items, both reasons side by side).

## Results

| Detector | Precision, new | 95% CI | Precision, earlier |
|---|---|---|---|
| format_error | 33/35 = 0.94 | [0.81, 0.98] | 34/35 |
| exact_repeat | 35/35 = 1.00 | [0.90, 1.00] | 35/35 |
| repeated_error | 17/35 = 0.49 | [0.33, 0.64] | 12/35 |
| redundant_view | 23/35 = 0.66 | [0.49, 0.79] | 31/35 |
| timeout | 9/28 = 0.32 | [0.18, 0.51] | 21/28 |
| output_overflow | 0/35 = 0.00 | [0.00, 0.10] | 0/35 |

- **Agreement with the earlier labels:** κ = 0.79 (waste vs not), 90% agreement. By audit:
  first audit κ 0.76, CLI audit κ 0.83.
- **Waste among unflagged steps:** 9/60 SWE-bench, 13/60 SWE-rebench, 2/60 CLI (earlier: 4, 6, 2).
  Pool-weighted recall falls to 0.34 / 0.25 / 0.36 (earlier: about 0.56 / 0.42 / 0.41).
- **Per-file redundancy-only steps:** 26/30 waste (earlier 28/30).

## Why the two passes disagree

1. **Timeouts (12 of 28 flips).** The new pass counts a *first* timeout of a new command as
   information ("the suite exceeds the limit"). The earlier pass counted any timeout with no
   output as waste. The rule allows both readings. Repeated timeouts are waste under either.
2. **Redundant views (8 flips).** The new labellers mostly assume that a large earlier output
   (12–20K characters) was cut in the middle in the agent's context, so re-reading it is not
   waste. The logs do not record what the harness showed the agent, so this is a judgement call.
3. **Unflagged steps (13 flips, mostly to waste).** Seeing the whole run exposes waste that the
   window hid. Examples:
   - a "verification" test run after a patch that had failed to apply;
   - a grep that repeats an earlier grep bug;
   - line ranges already printed by earlier greps.

   These look like real misses by the detectors and by the earlier pass.

## What changes for the paper

- Only format errors and exact repeats keep high precision under both passes.
- **Restricted to those two types, the headline gets stronger, not weaker**
  (`robust_rank_high_precision` in `results/agent_level/variance_components.json`).
  - Agent share 0.16–0.77, task share 0.00–0.07, on every multi-config dataset.
  - On Terminal-Bench the agent now leads: 0.45 vs 0.03 (Terminus-2), 0.25 vs 0.01 (harnesses).
  - Within (agent, task), this stricter waste gives failure AUROC 0.47–0.53 on all 7 datasets.
- Prevalence numbers are lower bounds, more so than before (recall 0.25–0.36).
