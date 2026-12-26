# E3 on gpt-oss-20b: reading (2026-12-26)

Design and readings: docs/novelty_plan.md (E3, fixed 2026-12-23; implementation 2026-12-24;
post-hoc state-faithful row set 2026-12-24). Numbers: summary.md (transcribed from the pod).

**Pre-registered reading: the reversal case.** On the main (strictly faithful) rows A*_20 = 0.741
[0.515, 0.955] >= 0.7 while the waste-rate monitor on the same prefixes is 0.50 [0.33, 0.64]. Per
the plan: *the information is in the prefix and the monitors miss it*; this moves our reading
toward "monitors could work" and is reported prominently. Not "no monitor could work".

What holds across all three row sets (strict, all prefixes, state-faithful post hoc):
- **The outcome is partly decided early and more so later.** F_k rises with k (about 0.2 at k = 5,
  0.25-0.3 at 20, 0.44-0.51 at 40 in the two larger sets). A*_k: 0.62-0.64 at k = 5, 0.71-0.74 at
  20, 0.77-0.79 at 40 (strict k = 40 is 0.64 on 26 prefixes; its F_40 = 0.92 [0.28, 1.73] is
  unstable). The beta-binomial values, which correct for 4 branches, are higher (0.77-0.80 at 5,
  0.80-0.83 at 20, 0.89-0.97 at 40).
- **Waste is not the signal.** The waste-rate AUROC is 0.41-0.59 everywhere, every CI covers 0.5
  except all-prefixes k = 20 (0.409 [0.326, 0.493], i.e. slightly more prefix waste with *more*
  success; not claimed). The waste odds ratio per wasted step is about 1 (CIs cover 1 in every row).
  Waste already incurred does not lower this run's future success with agent and task fixed.
- **The gap A*_k minus waste monitor is 0.2-0.3**: room for a better monitor than waste.

Predictions (novelty_plan): F_5 < 0.1 not met (0.19-0.23, lower CI bounds 0.04-0.06); A*_5 < 0.6
not met (0.62-0.64, CIs cover 0.6); F_k rises with k: met; waste coefficient near 0: met.

What this changes in the paper:
- The run-level null for waste-based monitors stands (and is now explained: waste so far carries no
  information about this run's fate), but it is **not** because the outcome is undetermined. A
  monitor that knew p(success | prefix) would reach about 0.7-0.8 within (agent, task) by 20-40 calls.
- Context: 2610.05572 puts the AUROC abort-only stopping needs at 0.84-0.93. The observed oracle
  is below that at k <= 20; only the corrected values at k = 40 reach it.
- M1 on the same prefixes (pre-registered, feature port pending) is now the important comparison.

Caveats: 26-75 strict prefixes per k; strict faithfulness is low on pod 2 (disk-order output of
read-only commands; docs/decisions.md); 1 runner error excluded. Replay check (model-free, for the
post-hoc set): 233 unfaithful prefixes, 14 with unknown mismatch lists replayed plus 5 known ones;
15 of the 19 state-faithful, 4 not; strictly faithful on the replay 0 (as expected); **agreement
check 5 of 5** (a fresh replay gives the same verdict as the branches). The summary above includes it.
