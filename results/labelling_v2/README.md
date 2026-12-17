# v2 detectors: held-out evaluation (2026-12-17)

**Rules** (`src/drw/waste.py`, `label_run_v2`). Designed on the 413 earlier audit steps; v1 is
unchanged and stays the pre-specified definition.

| Rule | Change from v1 |
|---|---|
| format_error | unchanged |
| exact_repeat | the workspace version advances only on edits that took effect (failed edits are detected from their output) |
| repeated_error | the failing command must be a near-identical retry (token Jaccard ≥ 0.6) of an earlier failure with the same error and no change since. Commands with inline code or file writes must be identical. |
| redundant_view | per-file reset, failed edits don't reset, test runs are not reads |
| timeout | only a repeated timeout of the same attempt, with no change since |
| output_overflow | dropped (0/35 waste in both earlier passes) |
| rerun_unchanged | new; **dropped after this evaluation** (7/24 waste, see below) |

**Held-out sample** (`scripts/sample_v2_labelling.py`, seed 31):
- 314 new steps from 900 runs that were not in any earlier audit;
- stratified by v2 flag within SWE-bench Verified, SWE-rebench and vendor CLIs, plus steps flagged
  by v1 but not v2;
- labelled blind by 17 Claude subagents at a higher reasoning effort, with full run context and
  the same instructions as `results/labelling_recheck`. Still not a human.

**Scoring** (`scripts/score_v2_labels.py`): inverse-probability weights per stratum, so v1 and v2
are estimated on the same items; 2000 within-stratum bootstrap draws.

| Detector set | Precision (all) | 95% CI | Recall (all) | 95% CI |
|---|---|---|---|---|
| v1, six rules | 0.79 | [0.73, 0.84] | 0.30 | [0.23, 0.41] |
| v2, as specified (with rerun_unchanged) | 0.87 | [0.81, 0.92] | 0.33 | [0.26, 0.44] |
| v2 final (without rerun_unchanged)* | 0.91 | [0.85, 0.96] | 0.32 | [0.25, 0.43] |
| v1 format errors + exact repeats only | 1.00 | | 0.20 | |

\*Dropping rerun_unchanged was decided on this sample, so the v2-final row is optimistic.

By benchmark (v1 → v2 final):

| Benchmark | Precision | Recall |
|---|---|---|
| SWE-bench Verified | 0.84 → 1.00 | 0.32 → 0.30 |
| SWE-rebench | 0.88 → 0.93 | 0.26 → 0.31 |
| Vendor CLIs | 0.49 → 0.66 | 0.40 → 0.45 (CI up to 1.0) |

## What worked and what did not

- **Precision improved, mostly by removing bad flags:** overflow, first timeouts, repeated-error
  flags after a script rewrite, test runs read as views. Steps that v1 flags and v2 does not are
  rarely waste: 7/45.
- **Recall did not improve** (about 0.3).
  - The waste the rules miss is mostly semantic: predictable outcomes, re-checking known facts by
    another route, re-reads split across many commands.
  - The rules cannot see these.
- **rerun_unchanged failed** (7/24):
  - edits made through scripts or tools are not recognised as edits, so re-runs after a real
    change looked unchanged;
  - some CLI commands that look identical are new experiments;
  - re-running a random generator gives new output.
- **CLI redundant views stay weak** (0.38). Most disagreements rest on the labellers' assumption
  that large earlier outputs were truncated in the agent's view, which the logs cannot confirm.

## Effect on the paper's results

Waste rate with v2-final (`data/<tag>_v2.parquet`, `scripts/build_v2_counts.py`, all v1 counts
reproduced exactly):

| Dataset | v1 | v2 final |
|---|---|---|
| SWE-bench Verified | 9.0% | 7.4% |
| SWE-rebench | 7.9% | 8.8% |
| SWE-rebench multilingual | 10.5% | 10.6% |
| Vendor CLIs | 3.2% | 2.8% |
| Vendor CLIs multilingual | 6.6% | 5.4% |
| TB2 Terminus-2 | 11.8% | 5.2% |
| TB2 harnesses | 5.1% | 2.4% |
| OpenHands corpus | 5.0% | 4.4% |

Variance components, rank waste, v2 final (`robust_rank_v2` in
`results/agent_level/variance_components.json`):
- **Agent share 0.18–0.75, task share 0.01–0.06** on every multi-config dataset.
- **Terminal-Bench:** agent 0.40 vs task 0.05 (Terminus-2) and 0.24 vs 0.06 (harnesses). It is no
  longer an exception.
- **Within (agent, task), v2 waste gives failure AUROC 0.47–0.52** on all 7 repeated-attempt
  datasets.

The claim holds under v1, v2 and the two-rule definition.
