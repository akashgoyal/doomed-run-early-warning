# Status (2026-12-15)

## Done
- Data: 36 mini-SWE-agent submissions on SWE-bench Verified, 17,965 labelled runs, 767k actions
  (`scripts/download.py`, `scripts/build_dataset.py`).
- Parser handles v1 text actions, v2 tool calls (chat and Responses layouts) and scaffold format
  rejections. Validated per submission: steps vs API calls, format-error rates.
- Six causal waste detectors, plus a content-based audit (`scripts/audit_detectors.py`,
  `results/detector_audit.json`, `results/detector_examples.md`).
- Main analysis (`scripts/analyze.py`): prevalence and cost, pooled vs same-task AUROC, a
  conditional logit with task strata and model fixed effects, prefix early warning on held-out
  tasks, and a stop rule vs a step-cap baseline (with bootstrap, `scripts/stop_rule_bootstrap.py`).
- Write-up: `docs/REPORT.md`.

- Multi-attempt data: SWE-rebench (28 configs × 110 tasks × 5 runs, 15,376 runs) plus 8 SWE-bench
  model families run 2–3 times. Same-model, same-task analysis with stop-rule bootstrap
  (`scripts/analyze_rebench.py`, `scripts/rebench_stop_bootstrap.py`, `scripts/analyze_swebench_repeats.py`).
- Reproducibility check: rebuilding the SWE-bench tables from raw and rerunning `analyze.py`
  reproduced 178/188 numbers exactly; the other 10 differ below 1e-4.
- Replication on SWE-rebench multilingual (13 configs × 111 tasks × 5 runs): same-model AUROC 0.53.
- Label audit (240 steps, labelled by Claude blind to flags, then reviewed with full run context):
  precision ≥0.95 for format_error, exact_repeat, redundant_view and timeout; repeated_error 0.45;
  output_overflow 0.00 (not waste). Recall is about 0.56 on SWE-bench and 0.42 on SWE-rebench, so
  prevalence is a lower bound (`scripts/score_labels.py`, `results/labelling/`).

## Headline
Waste is common (8–9% of actions, 5–8% of spend directly) and mostly a model trait (ρ = −0.84 across
28 SWE-rebench configs). Among a model's own 5 attempts at a task, waste does not predict which
one fails (AUROC 0.52 [0.50, 0.54]; early warning ≈ 0.50). Only format errors carry some
within-model signal. As a stop rule, waste beats a step cap by 3.5–3.9 points of compute at 1–2% of
resolved runs lost (lower CI bound 0.0–0.6).

## Open / next
- Agentic CLIs in SWE-rebench (new converters needed).
- Human spot-check of the Claude labels; per-file reset for the redundancy rule.
- Full-text verification of related work.
