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

## Headline
Waste is common (9.4% of actions) and costs 7.5–25% of spend. It's mostly a model trait (ρ = −0.45
with resolve rate). Within a task and controlling the model, it predicts failure only weakly (within-model
same-task AUROC 0.53). As a stop rule it beats a step cap by about 2 points of compute at 2% loss
(CI just excludes 0).

## Open / next
- Multi-attempt data for a true same-model, same-task test (Nebius set needs huggingface.co
  allowed, or GPU re-runs with gpt-oss-20b on vLLM).
- Hand-labelled gold set for detector precision and recall.
- Full-text verification of related work.
