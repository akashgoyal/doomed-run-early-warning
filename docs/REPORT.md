# Wasted effort in coding-agent runs: how much, what it costs, and whether it signals failure

*Status: first full pass (2026-12-15). All numbers come from `results/results.json`,
`results/stop_rule_bootstrap.json` and `results/detector_audit.json`, produced by the scripts in `scripts/`.*

## Bottom line

1. **Waste is common and costs real money, but it's not the main cost.** 9.4% of all agent actions
   are wasted, and 78% of runs contain at least one. Wasted actions directly account for **7.5% of
   spend ($530 of $6,918)**. Counting the extra context they leave behind for later calls raises the
   upper bound to **25% ($1,667)**.
2. **Waste is mostly a model property.** Stronger models waste less (model-level Spearman ρ = −0.45,
   p = 0.006, 36 models). Format errors alone are 37% of all wasted actions. They range from 0% for
   most Claude and v2 models to 25% of actions for GPT-5-nano.
3. **Within a task, waste barely ranks runs once model strength is controlled.** Raw same-task AUROC
   of a run's waste rate is 0.62 [0.61, 0.64]. Ranking each run's waste *within its own model* drops
   it to 0.53. A conditional logit (strata = task, model fixed effects) still finds a statistically
   clear effect: odds of failure ×1.18–1.52 per SD of waste depending on the transform, p < 1e-9. So
   the effect is real but small. Early-warning classifiers that already know the model gain nothing
   from waste features (same-task AUROC 0.767 vs 0.766 at k = 10 steps).
4. **As a stop rule, waste beats a plain step cap only slightly.** "Stop after 15 wasted actions"
   saves 14.3% of token-weighted compute and stops 1.6% of eventually-resolved runs (test tasks). At
   matched loss, that's **+2.1 points of compute saved vs a step cap at 2% resolved-runs lost (95% CI
   +0.1 to +3.9)**. The gain is marginal and the interval only just excludes zero.

This replicates the pattern in recent failure-prediction work: signals that look predictive across
runs fall to near chance once task difficulty and model strength are held fixed. What's new here is
the scale and the cost accounting of waste on a fixed scaffold, plus the controlled test.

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

## Threats to validity

- **One run per (model, task).** "Same task" means different models on the same task, so the
  same-task test controls task difficulty but not model strength. We add model control with fixed
  effects and within-model ranks. A clean test needs several attempts per (model, task). The
  Nebius SWE-agent set may provide them, but huggingface.co is blocked from this environment.
- **Cost proxy.** Characters stand in for tokens, and output is weighted 4×. Real per-call token
  counts aren't recorded consistently across versions. Run-level dollar totals use the recorded
  `instance_cost`.
- **Detectors.** Rule-based and tuned by inspection on random runs from all submissions, not on the
  test split. Recall is unknown: no hand-labelled gold set yet.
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
```

## Suggested next steps

1. Get multi-attempt data (several attempts per model and task) for a true same-model,
   same-task test: the Nebius set (needs huggingface.co allowed), or re-run mini-SWE-agent with one
   open model several times (needs a GPU, e.g. gpt-oss-20b on vLLM).
2. Hand-label ~300 steps to measure detector precision and recall.
3. Re-check the literature gap against full texts.
4. Test whether *interventions* (feed format errors back with an example; collapse repeated
   outputs) cut waste cost without lowering resolve rate.
