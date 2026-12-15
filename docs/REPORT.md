# Wasted effort in coding-agent runs: how much, what it costs, and whether it signals failure

*Status: second pass (2026-12-15), adding a same-model, same-task test on multi-attempt data. All
numbers come from the JSON/CSV files in `results/`, produced by the scripts in `scripts/`.*

## Bottom line

1. **Waste is common and costs real money, but it's not the main cost.** Measured on two datasets:
   - SWE-bench Verified: 9.4% of agent actions are wasted. They directly cost **7.5% of spend ($530
     of $6,918)**, with an upper bound of 25%.
   - SWE-rebench: 7.9% of actions wasted, **4.9% of spend directly ($600 of $12,250)**, with an upper
     bound of 10%.
   - Three-quarters of runs contain some waste.
   - A blind label audit of 240 steps (labelled by Claude, not a human) finds ≥95% precision for
     format errors, exact repeats, redundant reads and timeouts, but only ~50% recall. These rates
     are lower bounds. Output overflow is not really waste; dropping it changes no conclusion.
2. **Waste is mostly a model trait.** Stronger models waste less: ρ = −0.45 across 36 models on
   SWE-bench, **ρ = −0.84 across 28 configurations on SWE-rebench**, and ρ = −0.95 across 13 on
   SWE-rebench multilingual.
3. **Waste does not predict which of a model's own attempts will fail.** On SWE-rebench (5
   independent runs per model and task), waste rate's AUROC for failure falls as more is held fixed:

   | Comparison | AUROC |
   |---|---|
   | Pooled | 0.585 |
   | Same task, any model | 0.651 |
   | Same task, same model | **0.52 [0.50, 0.54]** |

   Early warning from the first 5–30 actions sits at 0.46–0.52 (chance). Two replications:
   - SWE-rebench multilingual (13 configs, 5 languages): 0.53 [0.50, 0.55].
   - SWE-bench Verified repeat runs (8 models run 2–3 times): 0.58 [0.54, 0.61]. The signal there
     comes almost entirely from format errors, in attempts whose scaffold version produced many of
     them.
4. **The one waste type that sometimes carries within-model signal is format errors** (odds ratio
   1.25 per SD on SWE-rebench, 2.1 on the SWE-bench repeats, but none on multilingual). Exact repeats, redundant reads and repeated errors
   carry none. **Within the same model and task, longer runs succeed more often** (odds ratio
   0.63–0.72 per SD). So "this run is dragging on" is not a failure signal either.
5. **As a stop rule, waste beats a plain step cap at low loss.** On SWE-rebench test tasks, at 1–2% of
   resolved runs lost it saves **+3.5 to +3.9 more points of compute** (95% CI lower bounds +0.6 and
   +0.0). Multilingual gives +5.9 [+3.0, +8.8] at 1%, and SWE-bench +2.1 [+0.1, +3.9] at 2%. The gain
   is consistent only at the lowest loss levels. Measured on pass@5 (does some attempt
   still solve the task), the gain is significant only for multilingual at 0.5% loss (+5.8 [+1.0, +7.7]). The rule works by cutting runs that pile up
   waste, which a length cap also catches eventually but later.

This replicates the pattern in recent failure-prediction work: signals that look predictive across
runs fall to chance once task difficulty and model strength are held fixed. The new contributions:
- a model-by-model cost accounting of wasted agent actions at scale, on two benchmarks (we found no
  prior one, but the literature check was abstract-level only);
- a true same-model, same-task test (5 attempts) showing waste is not an early failure signal;
- evidence that waste is still useful as a cheap compute-saving stop rule at low loss.

## Data

- **Source:** SWE-bench Verified, mini-SWE-agent (bash-only) leaderboard submissions, from the
  public `swe-bench-submissions` S3 bucket. Pinned to SWE-bench/experiments commit
  `40f164d5` (`data/experiments_commit.txt`).
- **Used:** 36 model submissions (scaffold v1.0.0–v2.0.0), **17,965 labelled runs, 767,042
  actions, all 500 tasks**, ~36 runs per task, and 426 tasks where some runs succeed and others fail.
  Overall resolve rate 63.0%.
- **Label check:** recomputed per-model resolve rates match the leaderboard to within 0.18 points
  on average (max 2.3).
- **Excluded** (see `docs/decisions.md`):
  - 5 v0.0.0 submissions: older trajectory format, partial labels.
  - 3 submissions with no data on S3.
  - Gemini 2.5 Flash: only 418 labelled tasks.
  - `gpt-5-2-codex`: byte-identical duplicate of `gpt-5-2-high`.
  - 83 runs with zero actions (API errors).

## Waste detectors (rule-based, causal: each uses only the current step and earlier ones)

| Type | Definition | Share of actions | Share of wasted actions |
|---|---|---|---|
| format_error | the scaffold rejected the reply (no runnable command, or several in text mode) | 3.5% | 37% |
| output_overflow | output too long, so the scaffold cut it | 1.9% | 20% |
| exact_repeat | same command, no edit since, **identical output** (timings/addresses masked) | 1.7% | 18% |
| redundant_view | read/search with ≥5 output lines, ≥80% already shown since the last edit | 1.9% | 17% |
| repeated_error | failed with the same error signature as the previous failure | 1.2% | 5% |
| timeout | command timed out | 0.3% | 3% |

**Audit** (`scripts/audit_detectors.py`, 1,000 random runs):
- Exact repeats: 99.8% of their output had already been seen in the run.
- Redundant views: 98% already seen on average, against 40% for unflagged views.
- Repeated errors: 82% already seen.

Random examples of each type are in `results/detector_examples.md` for manual review. The audit
shaped two definition changes, both logged: the first version of exact-repeat matched only 80%
identical outputs, and the first redundant-view rule barely beat unflagged views.

### Label audit: precision and recall against a blind labelled sample

`scripts/sample_for_labelling.py` drew 240 steps (seed 7): 20 per waste type (10 SWE-bench,
10 SWE-rebench) plus 120 random unflagged steps. **The labeller is Claude (the model running this
project), not a human.** It labelled each step blind to the flags and stratum, using the
4 previous steps and neutral lookups, under a rule fixed beforehand: *wasted* = the step yields
no usable information or progress (it was not executed, re-fetches information already in context
with no change since, or repeats a failure without change). Verification after an edit is not
waste. A second pass (`scripts/review_labels.py`) reloaded every disagreement and every
unflagged item in full. It changed 16 of the 240 labels (12 to waste, 2 to not waste, 2 to
unsure). Most changes came from earlier reads that fell outside the 4-step window. Both passes are
saved: `results/labelling/labels.jsonl` (blind) and `labels_reviewed.jsonl`, scored by
`scripts/score_labels.py`.

| Detector | Precision, reviewed (yes/n) | 95% CI | Blind pass |
|---|---|---|---|
| format_error | 20/20 | [0.84, 1.00] | 20/20 |
| exact_repeat | 20/20 | [0.84, 1.00] | 19/20 |
| redundant_view | 19/20 | [0.76, 0.99] | 16/20 |
| timeout | 20/20 | [0.84, 1.00] | 20/20 |
| repeated_error | 9/20 (SWE-bench 9/10, SWE-rebench 0/10) | [0.26, 0.66] | 6/20 |
| output_overflow | 0/20 (11 unsure) | [0.00, 0.16] | 0/20 |

Notes on the two weak detectors:
- **output_overflow** is a cost signal, not waste. A truncated read still yields useful head and
  tail lines. On SWE-rebench the `truncated` flag also fires on short, readable outputs.
- **repeated_error** on SWE-rebench mostly flags agents that rewrite a test script and hit
  another error with the same exit-code signature. That is iteration, not repetition.

**Recall is moderate.** 10 of 120 unflagged steps (8%, CI [5%, 15%]) are waste, mostly re-reads
just past an edit to an unrelated file. The redundancy rule resets on *any* edit, not per file.
Weighting by pool sizes, the detectors catch an estimated **56% of wasted steps on SWE-bench and
42% on SWE-rebench** (47% and 33% if unsure counts as waste). Weighted precision of the flags
is 77% (SWE-bench) and 96% (SWE-rebench). Precision ÷ recall puts the true number of wasted steps
at about 1.4× (SWE-bench) to 2.3× (SWE-rebench) the flagged count. The prevalence and cost figures
above are therefore conservative. This is a step-count correction: missed waste is mostly short
re-reads, so the cost correction is likely smaller.

**Do the conclusions depend on the weak detectors?** No (`scripts/waste_sensitivity.py`,
`results/waste_sensitivity.json`). Same-task AUROC of the waste rate, 95% cluster-bootstrap CI:

| Waste definition | SWE-bench, same task | SWE-rebench py, same task and model | Multilingual, same task and model |
|---|---|---|---|
| All six types (main) | 0.62 [0.61, 0.64] | 0.52 [0.50, 0.54] | 0.53 [0.50, 0.55] |
| Without output_overflow | 0.61 [0.59, 0.62] | 0.52 [0.50, 0.54] | 0.53 [0.50, 0.55] |
| Only the 4 validated types | 0.60 [0.59, 0.62] | 0.52 [0.50, 0.54] | 0.53 [0.50, 0.55] |

Dropping overflow lowers SWE-bench waste prevalence from 9.4% to 7.5% of actions. It barely
changes SWE-rebench (7.9% to 7.8%).

## Results

### RQ1: prevalence and cost
- Wasted actions: 9.4% of all actions. Runs with any waste: 77.8%. Median per-run waste rate: 5.3%.
- Cost attribution: each call's cost is shared out in proportion to its prompt size plus 4× its
  output. "Direct" counts only the wasted calls themselves. "Upper" also charges each wasted step's
  text for every later call that re-reads it. That's an upper bound, because prompt caching
  discounts re-reads.
- Waste rate in resolved runs is 6.9%; in failed runs it's 12.7%.
- Largest wasted dollars (direct): Devstral 2512 ($79, 23% of its spend), Devstral Small ($40, 34%),
  GLM-5 ($40), GPT-5.1 ($38, 25%).

![waste vs resolve](../results/fig_waste_vs_resolve.png)

### RQ2: does waste predict failure? (whole run)

| Signal | Pooled AUROC | Same-task AUROC |
|---|---|---|
| waste rate | 0.572 | 0.623 [0.609, 0.635] |
| waste rate, percentile within own model | — | 0.534 |
| format-error rate | 0.575 | 0.616 |
| exact-repeat rate | 0.531 | 0.529 |
| redundant-view rate | 0.506 | 0.463 |
| log(#steps) | 0.557 | 0.411 |

A conditional logit (strata = task, model fixed effects, 15,312 runs on mixed-outcome tasks) gives
these odds ratios for failure per SD:

| Waste measure | Odds ratio | p |
|---|---|---|
| waste rate, linear | 1.52 | 2e-47 |
| waste rate, log1p | 1.31 | 1e-16 |
| waste rate, within-model percentile | 1.18 | 4e-10 |
| waste rate, trimmed at ≤50% | 1.34 | 6e-22 |
| format errors | 1.45 | 6e-40 |
| exact repeats | 1.23 | 3e-17 |
| repeated errors | 1.20 | 1e-14 |
| redundant views | 1.00 | 0.97 |
| output overflow | 0.97 | 0.34 |
| run length | 0.99 | 0.70 |

Run length carries no signal once task and model are fixed. Its below-0.5 same-task AUROC comes
from stronger v2 models taking more steps.

### RQ3: early warning from the first k actions (held-out test tasks)

![early warning](../results/fig_early_warning.png)

Same-task AUROC at k = 10 (9% of runs had already ended and are excluded):

| Features | Same-task AUROC |
|---|---|
| raw count of wasted actions | 0.581 |
| logistic regression on waste counts | 0.598 |
| model identity only | 0.766 |
| model + waste | 0.767 |

Within a task, model identity is the dominant predictor (different models solve the same task at
different rates). Waste adds nothing on top of it at any k from 5 to 30. Adding activity features
(edits, test runs, error count) even *lowers* same-task AUROC. They pick up between-task
differences, which help pooled AUROC but not ranking within a task.

### RQ4: a stop rule
- Rule: stop a run once it has accumulated m wasted actions. m is tuned on dev tasks for maximum
  savings with ≤2% of resolved runs lost, which gives m = 15.
- On test tasks: 3.2% of runs stopped, 14.3% of compute saved, 1.6% of resolved runs stopped,
  and 70% of the stopped runs would have failed.
- Plain step cap tuned the same way (L = 125): 11.8% saved at 1.4% lost.
- Bootstrap over test tasks, difference in compute saved at matched loss (`stop_rule_bootstrap.json`):

| Resolved runs lost | Waste rule minus step cap | 95% CI |
|---|---|---|
| 1% | +1.7 pts | [−0.2, +3.6] |
| 2% | +2.1 pts | [+0.1, +3.9] |
| 3% | +1.9 pts | [+0.0, +3.9] |
| 5% | +1.0 pts | [−1.0, +3.0] |

![stop rule](../results/fig_stop_rule.png)

Caveat: the simulation counts tokens only. A stopped run could have been retried, and a stopped
"resolved" run is counted as lost even if it might have been rescued.

## Same-model, same-task test (multi-attempt data)

### SWE-rebench: 5 independent runs per model and task
- **Data:** `nebius/SWE-rebench-leaderboard-trajectories`, subset `python_spring2026`, HF commit
  `ed7fa382` (`data/rebench_commit.txt`), CC-BY-4.0.
  - Common scaffold `swelike-py` only: **28 model configurations × 110 decontaminated Python tasks
    (Mar–May 2026) × 5 runs = 15,376 runs, 893k actions**.
  - 952 of the 3,079 (config, task) groups have mixed outcomes. Resolve rate 44.7%.
  - Converted by `src/drw/rebench.py` and labelled with the same detectors
    (`scripts/build_rebench.py`, `scripts/analyze_rebench.py`).
- **Waste prevalence:** 7.9% of actions. By type: format errors 3.2%, redundant reads 3.4%, exact
  repeats 1.7%, repeated errors 0.3%. 75% of runs have some waste. Direct cost $600 of the $12,250
  spent by configs that report cost (4.9%); upper bound $1,274.
- **Whole-run AUROC for failure, by level of control** (`results/rebench_results.json`):

| Signal | Pooled | Same task, any model | Same task, same model |
|---|---|---|---|
| waste rate | 0.585 | 0.651 | **0.520 [0.501, 0.539]** |
| # wasted actions | 0.602 | 0.642 | 0.494 |
| format-error rate | 0.556 | 0.622 | 0.509 |
| exact-repeat rate | 0.543 | 0.554 | 0.506 |
| redundant-view rate | 0.541 | 0.523 | 0.488 |
| log(#steps) | 0.562 | 0.520 | **0.447 [0.429, 0.468]** |

- **Conditional logit** (strata = config × task, 4,756 runs in mixed groups), odds ratio for
  failure per SD:

| Feature | Odds ratio | p |
|---|---|---|
| waste rate | 1.29 | 2e-6 |
| log1p waste rate | 1.12 | 0.03 (so the linear effect comes from a few heavy-waste runs) |
| log #steps | 0.63 | 4e-9 |
| format errors | 1.25 | 0.001 |
| exact repeats | 1.27 | 2e-4 |
| output overflow | 1.14 | 0.009 |
| repeated errors | n.s. | |
| redundant views | n.s. | |
| timeouts | n.s. | |

- **Early warning** (first k actions; classifier fitted on dev tasks with within-group centring,
  scored within groups on test tasks): AUROC 0.46–0.52 for waste, activity, and both, at every k
  from 5 to 30. Raw prefix waste count gives 0.50–0.52. All of these sit within ±0.04 of chance; the
  figure's axis is zoomed in.

![rebench same model](../results/fig_rebench_same_model.png)

- **Stop rule** (`results/rebench_stop_rule.csv`, `results/rebench_stop_bootstrap.json`; test tasks,
  bootstrap over tasks). Extra compute saved by "stop after m wasted actions" over a plain step cap,
  at matched loss:

| Matched loss | Difference | 95% CI |
|---|---|---|
| 1% of resolved runs | +3.5 pts | [+0.6, +7.5] |
| 2% of resolved runs | +3.9 pts | [+0.0, +7.6] |
| 3% of resolved runs | +3.5 pts | [−0.8, +7.2] |
| 0.5% of pass@5 | +1.8 pts | [−2.2, +9.4] |
| 1% of pass@5 | +4.7 pts | [−2.1, +9.5] |

![rebench stop rule](../results/fig_rebench_stop_rule.png)

### Replication 1: SWE-bench Verified models run more than once
- **Data:** 8 model families, each run 2–3 times on mini-SWE-agent: Claude Haiku 4.5, Sonnet 4.5,
  Opus 4.5, Gemini 3 Flash, Gemini 3 Pro, GPT-5.2 (×3), GPT-5-mini, DeepSeek V3.2.
  - That's 17 attempts, 8,477 runs and 677 mixed (family, task) groups.
  - Two of the attempts were found in the S3 bucket but aren't on the leaderboard (Haiku 4.5 v1.17.1,
    Gemini 3 Flash preview v1.17.3).
  - Attempts differ in scaffold version or effort setting, so attempt fixed effects absorb those
    shifts (`scripts/analyze_swebench_repeats.py`, `results/swebench_repeats_results.json`).
- **Same-family, same-task AUROC:**
  - waste rate ranked within its own attempt: 0.58 [0.54, 0.61];
  - format-error rate alone: 0.61;
  - exact repeats 0.50, redundant views 0.46;
  - log #steps 0.39 (longer runs succeed more).
- **Conditional logit** (strata = family × task, attempt fixed effects), odds ratio per SD:

| Feature | Odds ratio | p |
|---|---|---|
| waste rate | 1.98 | 1e-6 |
| log1p waste rate | 1.41 | 5e-5 |
| format errors | 2.15 | 8e-5 |
| exact repeats | n.s. | |
| repeated errors | n.s. | |
| redundant views | n.s. | |
| log #steps | 0.72 | 0.01 |

### Replication 2: SWE-rebench multilingual (Go, Java, Python, Rust, TypeScript)
- **Data:** subset `multilingual_2026_07`, common scaffold `swelike`: **13 configs × 111 tasks × 5 runs
  = 7,215 runs, 547k actions**, 537 mixed groups (`results/rebench_ml_results.json`).
  - Built with `scripts/build_rebench.py ... ml` and analysed with `scripts/analyze_rebench.py ... rebench_ml`.
  - This subset reports no costs, so there are no dollar figures for it.
- **Prevalence:** 10.5% of actions wasted. Config-level ρ (resolve rate vs waste) = −0.95 (13 configs).
- **Waste rate AUROC:**

| Comparison | AUROC |
|---|---|
| Pooled | 0.641 |
| Same task, any model | 0.733 |
| Same task, same model | **0.527 [0.501, 0.553]** |

  For log #steps, same model and task: 0.487 [0.459, 0.513].
- **Conditional logit** (config × task strata): nothing significant. Waste rate gives an odds ratio
  of 1.08 (p = 0.43). Every waste type is n.s.; format errors give 0.91 (p = 0.49).
- **Early warning:** 0.49–0.55 at k = 5–30.
- **Stop rule vs step cap** (`results/rebench_ml_stop_bootstrap.json`):

| Matched loss | Difference | 95% CI |
|---|---|---|
| 1% of resolved runs | +5.9 pts | [+3.0, +8.8] |
| 2% of resolved runs | +2.7 pts | [−0.8, +6.5] |
| 0.5% of pass@5 | +5.8 pts | [+1.0, +7.7] |
| 2% of pass@5 | −1.3 pts | [−6.9, +2.7] |

### Reading the three together
Across three datasets, run-to-run variation in waste within one model says little about which
attempt fails. The partial exception is format errors: an attempt that keeps failing to issue valid actions is more likely to
fail. That effect is larger where a scaffold version makes format errors common (the SWE-bench v1
text-action attempts). Behaviours that look like "spinning" (repeats, re-reading, repeating an
error) don't separate a model's failed attempts from its successful ones.

## Threats to validity

- **Multi-attempt coverage.** In the main SWE-bench analysis each model ran each task once. The
  same-model test therefore relies on SWE-rebench (110 tasks, Python only, one scaffold) and on 8
  SWE-bench families whose attempts differ in scaffold version. SWE-rebench "cost" is reported by
  the harness, and open-weight configs report $0, so dollar figures cover paid configs only.
- **Cost proxy.** Characters stand in for tokens, and output is weighted 4×. Real per-call token
  counts aren't recorded consistently across versions. Run-level dollar totals use the recorded
  `instance_cost`.
- **Detectors.** Rule-based and tuned by inspection on random runs from all submissions, not on the
  test split. The label audit gives precision ≥0.95 for four types, but overflow and (on SWE-rebench)
  repeated errors are mostly not waste. Recall is about 0.4–0.56. The labeller was Claude, blind to
  flags, with a full-context second pass, not a human annotator. A human spot-check of
  `results/labelling/labels_reviewed.jsonl` is the obvious next validation.
- **Scaffold versions.** Versions differ (v1 text actions vs v2 tool calls). v2 hides rejected
  replies, so its format-error counts come only from the scaffold's error messages.
- **Literature.** The related-work notes (`docs/related_work.md`) were checked from abstracts only
  and need full-text verification.

## Reproduce

```
uv sync
git clone https://github.com/SWE-bench/experiments /tmp/experiments && git -C /tmp/experiments checkout 40f164d5b8f1d249bf95a6df8b74b577fd8e519d
uv run python scripts/download.py /tmp/experiments data/raw          # ~30 GB incl. excluded v0 runs
uv run python scripts/build_dataset.py data/raw data
uv run python scripts/analyze.py data results
uv run python scripts/stop_rule_bootstrap.py data results
uv run python scripts/audit_detectors.py data/raw results 1000
uv run python scripts/download.py /tmp/experiments data/raw --extra   # unlisted repeat runs
bash scripts/download_rebench.sh data/raw_rebench                     # ~620 MB
uv run python scripts/build_rebench.py data/raw_rebench data
uv run python scripts/analyze_rebench.py data results
uv run python scripts/rebench_stop_bootstrap.py data results
uv run python scripts/analyze_swebench_repeats.py data results
# multilingual (files fetched by download_rebench.sh):
uv run python scripts/build_rebench.py data/raw_rebench data ml
uv run python scripts/analyze_rebench.py data results rebench_ml
uv run python scripts/rebench_stop_bootstrap.py data results rebench_ml
# label audit (labels themselves are in results/labelling/)
uv run python scripts/sample_for_labelling.py data/raw data/raw_rebench results/labelling
uv run python scripts/score_labels.py
uv run python scripts/review_labels.py data/raw data/raw_rebench --scan
uv run python scripts/waste_sensitivity.py
```

## Suggested next steps

1. Repeat the same-model test on agentic CLIs (Claude Code, Codex, Cursor in SWE-rebench), which
   need their own event converters.
2. Make the redundancy rule reset per file (the main source of misses in the label audit), drop
   overflow from the waste definition, and have a human spot-check the labels.
3. Re-check the literature gap against full texts.
4. Test whether *interventions* (feed format errors back with an example; collapse repeated
   outputs) cut waste cost without lowering resolve rate.
