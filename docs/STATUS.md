# Status (2026-12-16)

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
- Agentic CLIs (Claude Code, Codex, Cursor, Junie; 3,080 Python + 1,665 multilingual runs, 5 per
  config × task): new converter `src/drw/cli.py`, `scripts/build_cli.py`. Waste 3.2% / 6.6% of
  actions; same-model AUROC 0.48 [0.44, 0.52] / 0.50 [0.45, 0.55]; effort level moves waste and
  success together (Opus 4.8: 7.7% → 1.2% waste, 53.6% → 63.2% resolved, low → xhigh); stop rule
  beats a cap on Python (+10.3 pts [+4.1, +16.8] at 2% loss), not on multilingual.
- Second label audit (173 steps, seed 11, `scripts/sample_cli_labelling.py`,
  `scripts/score_cli_labels.py`, `results/labelling_cli/`). CLI precision: exact_repeat 15/15,
  format_error 14/15, redundant_view 12/15, repeated_error 3/15, output_overflow 0/15. CLI recall is
  about 0.41. Timeouts were 1/8, which exposed two converter bugs; after the fix in `src/drw/cli.py`
  11 CLI timeout steps remain and all CLI results were rerun.
- Per-file redundancy variant (`w_redundant_view_pf`, `scripts/build_redundancy_pf.py`,
  `data/*_pf.parquet`). Its extra flags are 93% waste (28/30). It catches 5 of the first audit's 10
  misses, which lifts recall to about 0.78 (SWE-bench) and 0.71 (SWE-rebench). Same-task AUROCs
  move by at most 0.01 (`results/waste_sensitivity.json`). Kept as a sensitivity check.

- Full-text literature check (`docs/related_work.md`, `results/lit/`): 38 arXiv queries, 492
  candidates, 35 read in full. Two 2026 papers (2609.30725, 2611.07238) already measure coding-agent
  waste and its cost, so we are not first; ours is broader and validated. The within-task null
  replicates 2610.05572 and 2610.35971. The stop-rule claim needs a between/within-task
  decomposition.

## Headline
Waste is common (8–9% of actions, 5–8% of spend directly) and mostly a model trait (ρ = −0.84 across
28 SWE-rebench configs). Among a model's own 5 attempts at a task, waste does not predict which
one fails (AUROC 0.52 [0.50, 0.54]; early warning ≈ 0.50). Only format errors carry some
within-model signal. As a stop rule, waste beats a step cap by 3.5–3.9 points of compute at 1–2% of
resolved runs lost (lower CI bound 0.6–1.2). The null holds for vendor agent CLIs too, which
waste less, mostly in a few runaway loops.

## Open / next
- Human spot-check of both Claude label sets; if confirmed, adopt per-file redundancy and drop
  overflow in the main definition (conclusions unchanged either way).
- Interventions (format-error feedback, collapsing repeated outputs) need a GPU for live runs.
- Stop-rule decomposition into between-task and within-task gain, against pre-execution task
  allocation (needed after the literature check).
