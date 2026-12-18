# Wasted effort in coding-agent runs: how much, what it costs, and whether it signals failure

*Status: fourth pass (2026-12-16), adding a same-model, same-task test on multi-attempt data,
a label audit, agentic CLIs (Claude Code, Codex, Cursor, Junie) and a second benchmark family,
Terminal-Bench 2.0 (terminal tasks, not issue fixing). All
numbers come from the JSON/CSV files in `results/`, produced by the scripts in `scripts/`.*

## Bottom line

**Paper claim (adopted 2026-12-16, `docs/positioning.md`): wasted effort is a property of the agent,
not of the run.** Model, scaffold and effort setting explain 0.36–0.65 of the variance in run waste
on SWE-style data, while the task explains 0.03–0.06, the mirror image of pass/fail. Hard and easy
tasks get the same waste. What is left per run is noise that does not predict failure. See "Waste is
a property of the agent" below. The findings that follow are its evidence and consequences.

1. **Waste is common and costs real money, but it's not the main cost.** Measured on two datasets:
   - SWE-bench Verified: 9.4% of agent actions are wasted. They directly cost **7.5% of spend ($530
     of $6,918)**, with an upper bound of 25%.
   - SWE-rebench: 7.9% of actions wasted, **4.9% of spend directly ($600 of $12,250)**, with an upper
     bound of 10%.
   - Three-quarters of runs contain some waste.
   - Vendor agent CLIs (Claude Code, Codex, Cursor, Junie on SWE-rebench) waste less: 3.2% of
     actions on Python, 6.6% multilingual, about 2% of spend. Their waste is concentrated in a few
     runaway loops, such as hundreds of no-op calls while a background job hangs.
   - Terminal-Bench 2.0 (8 models, one scaffold, terminal tasks): **11.8% of agent turns wasted,
     9.2% of spend per run directly** ($19 of $307 for the two models that report cost), upper bound 24%. Here much of the waste
     is a stuck terminal: a hung command, an unclosed heredoc or an interactive prompt the agent
     has to kill. Across 11 other Terminal-Bench harnesses waste is lower, 5.1% of actions.
   - A blind label audit of 240 steps (labelled by Claude, not a human) finds ≥95% precision for
     format errors, exact repeats, redundant reads and timeouts, but only ~50% recall. These rates
     are lower bounds. Output overflow is not really waste; dropping it changes no conclusion.
     A second blind audit of 173 steps covers the agentic CLIs and the main source of misses
     (redundancy that resets on any edit). Format errors, exact repeats and redundant reads hold up
     on CLIs too (14/15, 15/15, 12/15). A per-file redundancy rule adds steps that are 93% waste
     and raises recall to about 0.7–0.8. Neither changes a conclusion.
2. **Waste is mostly a model trait.** Stronger models waste less: ρ = −0.45 across 36 models on
   SWE-bench, **ρ = −0.84 across 28 configurations on SWE-rebench**, and ρ = −0.95 across 13 on
   SWE-rebench multilingual. The same holds across 8 agent-CLI configs (ρ = −0.69). It is weaker on
   Terminal-Bench 2.0 (ρ = −0.29, 8 models, n.s.): the two strongest models print long outputs that
   get truncated and kill long commands. Counting only error-type waste (format errors, repeats,
   repeated errors, re-reads) gives ρ = −0.64 (p = 0.09). Across 11 other Terminal-Bench harnesses,
   ρ = −0.53 (p = 0.10). There, the harness matters more than the model: Claude Opus 4.6 resolves
   62.9–76.4% and wastes 2.9–10.6% depending on the harness, with no consistent link between the two. Within one model it
   holds across effort levels: Claude Opus 4.8 in Claude Code wastes 7.7% at low effort and 1.2% at
   xhigh, and resolves 53.6% and 63.2%.
3. **Waste does not predict which of a model's own attempts will fail.** On SWE-rebench (5
   independent runs per model and task), waste rate's AUROC for failure falls as more is held fixed:

   | Comparison | AUROC |
   |---|---|
   | Pooled | 0.585 |
   | Same task, any model | 0.651 |
   | Same task, same model | **0.52 [0.50, 0.54]** |

   Early warning from the first 5–30 actions sits at 0.46–0.52 (chance). Two replications:
   - SWE-rebench multilingual (13 configs, 5 languages): 0.53 [0.50, 0.55].
   - Agentic CLIs (8 configs Python, 3 multilingual): 0.48 [0.44, 0.52] and 0.50 [0.45, 0.55]. Even
     format errors carry no signal there.
   - Terminal-Bench 2.0 (8 models × 89 tasks × 5 attempts, a different task family): 0.53
     [0.49, 0.57], and 0.52–0.53 under every waste definition in the sensitivity analysis.
   - Terminal-Bench 2.0 with 11 other harnesses (Claude Code, Gemini CLI, Judy, NexAU, Wecode, vix,
     Terminus-KIRA, Meta-Harness): 0.53 [0.50, 0.57].
   - The Nebius OpenHands corpus (1 open-weights model, 6,306 tasks, about 10.6 attempts each,
     67k runs), the corpus used by the controlled studies: **0.500 [0.489, 0.514]**.
   - SWE-bench Verified repeat runs (8 models run 2–3 times): 0.58 [0.54, 0.61]. The signal there
     comes almost entirely from format errors, in attempts whose scaffold version produced many of
     them.
4. **The one waste type that sometimes carries within-model signal is format errors** (odds ratio
   1.25 per SD on SWE-rebench, 2.1 on the SWE-bench repeats, but none on multilingual). Exact repeats, redundant reads and repeated errors
   carry none. **Within the same model and task, longer runs succeed more often** (odds ratio
   0.63–0.72 per SD). So "this run is dragging on" is not a failure signal either.
5. **The waste stop rule is not a useful method.** Against a plain step cap at matched loss it
   saves a little more compute:
   - SWE-rebench: +3.3 [+1.0, +7.0] points at 1% of resolved runs lost.
   - SWE-bench: +2.1 [+0.1, +3.9] at 2%.
   - Python CLIs: +10.5 [+4.1, +16.8] at 2%, from runaway loops.
   - Multilingual and multilingual CLIs: no gain.
   - Terminal-Bench 2.0: **worse than a cap**, −9.5 [−20.4, −2.3] points at 1%; with the other
     harnesses, −2.0 [−11.3, +2.8].

   A decomposition (`scripts/stop_decomposition.py`) shows the gain is almost entirely
   **between-task**. Shuffling each run's stop point among its 5 attempts keeps most of the gain;
   the within-task part is about +1 point and never significant. Skipping predicted-to-fail
   (config, task) pairs *before* running saves 25–36% of compute at 1% loss, far more than any stop
   rule (2–9%). This confirms the critique in arXiv 2610.35971 and 2610.05572.
   - *Correction:* an earlier version reported +5.9 [+2.7, +8.7] for multilingual at 1% loss. That
     was an interpolation artifact: the coarsest rule already lost 2.6% of resolved runs, and the
     code silently extrapolated. It is now fixed in all stop-rule scripts.

This replicates the pattern in recent failure-prediction work (arXiv 2610.05572, 2610.35971):
signals that look predictive across runs fall to chance once task difficulty and model strength are
held fixed. A table across all eight datasets ("Why the two literatures disagree")
shows the fade directly: same task, any model 0.53–0.73; same model 0.52–0.58; same model and task
0.48–0.53. A full-text literature check (`docs/related_work.md`) changes what we can claim:
- **Not first.** Two 2026 papers already measure wasted effort and its cost in coding agents:
  arXiv 2609.30725 (3 behaviours, 1,200 trajectories, 4 configs, up to 22.75% of cost) and
  2611.07238 (LLM-judged token waste, about 18% of output tokens).
  - Our contribution is breadth and validation: about 53k runs, 107 configs, two benchmark families
    (SWE-style issue fixing and Terminal-Bench terminal tasks) and vendor CLIs, with cheap online-computable detectors and a blind label audit.
- **A replication, extended.** The within-task null for waste replicates on frontier leaderboard
  configs, 5 languages, vendor CLIs and a non-SWE benchmark (Terminal-Bench 2.0), broken down by waste type. The two concurrent papers used
  open-weight OpenHands/SWE-agent corpora.
- **Possibly new within-model results.**
  - The effort ladder: Opus 4.8 wastes less and solves more at higher effort.
  - A strong capability–waste link across configs (ρ = −0.84 on SWE-rebench with step-weighted waste; −0.78 with per-run means, the measure used in the agent-level section). This contrasts with 2611.07238,
    which sees no clear waste–success trade-off across 6 models.
- **The stop rule does not survive.** As 2610.35971 found for learned monitors, its gain over a
  step cap is between-task allocation, and pre-execution task skipping beats it by 13–30 points of
  compute (see "Where the stop rule's gain comes from").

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

| Waste definition | SWE-bench, same task | SWE-rebench py, same task and model | Multilingual, same task and model | CLI py, same task and config | CLI multilingual, same task and config |
|---|---|---|---|---|---|
| All six types (main) | 0.62 [0.61, 0.64] | 0.52 [0.50, 0.54] | 0.53 [0.50, 0.55] | 0.48 [0.45, 0.52] | 0.50 [0.45, 0.55] |
| Without output_overflow | 0.61 [0.59, 0.62] | 0.52 [0.50, 0.54] | 0.53 [0.50, 0.55] | 0.48 [0.44, 0.51] | 0.48 [0.43, 0.53] |
| Only the 4 validated types | 0.60 [0.59, 0.62] | 0.52 [0.50, 0.54] | 0.53 [0.50, 0.55] | 0.49 [0.45, 0.53] | 0.47 [0.42, 0.52] |
| Per-file redundancy, all six types | 0.62 [0.61, 0.63] | 0.51 [0.49, 0.53] | 0.52 [0.49, 0.54] | 0.49 [0.45, 0.53] | 0.49 [0.44, 0.54] |
| Per-file redundancy, 4 validated types | 0.60 [0.58, 0.61] | 0.50 [0.49, 0.52] | 0.52 [0.50, 0.55] | 0.48 [0.45, 0.52] | 0.47 [0.42, 0.52] |

Dropping overflow lowers SWE-bench waste prevalence from 9.4% to 7.5% of actions. It barely
changes SWE-rebench (7.9% to 7.8%). The per-file rule raises flagged prevalence to 10.3%
(SWE-bench), 9.2% (SWE-rebench py), 11.3% (multilingual), 3.5% (CLI py) and 6.9% (CLI multilingual).

### Second label audit: agentic CLIs and per-file redundancy

**Per-file redundancy variant.** The first audit's misses were mostly re-reads after an edit to a
*different* file, because the main rule clears everything it has seen on any edit.
`w_redundant_view_pf` (in `src/drw/waste.py`) keeps a separate seen set per file:
- A successful edit clears only the edited files' sets.
- It clears everything when the target is unknown, when the step touches the whole tree
  (`git checkout/stash/apply`, `patch`, `find -delete`, `xargs`), or when it changes the
  environment (installs).
- The flag fires on a view of ≥5 lines with ≥80% of them already seen.

`scripts/build_redundancy_pf.py` re-labels all five datasets from raw and stores the flagged steps
in `data/*_pf.parquet`. It also asserts the main flags are unchanged, which they are for every run.
The variant flags 24,262 steps vs 16,292 on SWE-bench, 40,954 vs 29,919 on SWE-rebench, and
1,705 vs 1,340 on CLI Python. **It is reported as a sensitivity check; the main definition is
unchanged** (decided before the second audit, see `docs/decisions.md`).

**Design.** `scripts/sample_cli_labelling.py` (seed 11) drew 173 steps:
- 15 CLI steps per detector (only 8 timeouts existed);
- 60 random unflagged CLI steps;
- 10 steps per benchmark (SWE-bench, SWE-rebench, CLI) flagged *only* by the per-file rule.

Each item shows the step, its 4 predecessors, and the earlier step whose output overlaps it most,
plus the edits made since. The labeller (Claude again, not a human) saw no flags or strata and
applied the same rule as the first audit. Labels are in `results/labelling_cli/labels.jsonl`;
`scripts/score_cli_labels.py` scores them (`scores.json`), and every disagreement is written up in
`disagreements.md`.

| Detector on CLI steps | Precision (yes/n) | 95% CI | First audit (common scaffold) |
|---|---|---|---|
| exact_repeat | 15/15 | [0.80, 1.00] | 20/20 |
| format_error | 14/15 | [0.70, 0.99] | 20/20 |
| redundant_view | 12/15 | [0.55, 0.93] | 19/20 |
| repeated_error | 3/15 | [0.07, 0.45] | 9/20 |
| timeout | 1/8 before the fix below, 1/1 after | | 20/20 |
| output_overflow | 0/15 | [0.00, 0.20] | 0/20 |

- **Timeouts exposed two converter bugs.** Claude Code's loose "timed out" text match fired on test
  output that merely mentioned timeouts. Cursor's "moved to background" marker was counted as a
  kill. `src/drw/cli.py` now uses only the harness's own timeout message, exit codes 124/137/143,
  and Cursor's `aborted` field. That leaves 11 CLI timeout steps across both slices, and the one
  audited timeout that survives is real waste. All CLI results above were rerun after the fix; the
  numbers moved by at most 0.006 AUROC.
- The one format-error "no" is a path-not-found error that still told the agent something.
  Repeated errors on CLIs are mostly retries after a change, as on SWE-rebench.
- **Recall.** 2 of 60 unflagged CLI steps are waste (3.3%, CI [0.9%, 11.4%]). Weighting by pool
  sizes, the detectors catch about 41% of CLI waste (46% with the per-file rule). Weighted
  precision of all CLI flags is 0.62, pulled down by overflow; without overflow it is above 0.8.
- **Per-file-only flags are waste.** 28 of 30 are labelled waste (93%, CI [0.79, 0.98]): 9/10
  SWE-bench, 9/10 SWE-rebench, 10/10 CLI. The other 2 are unsure, and none is labelled not waste.
- **They fix half the first audit's misses.** Of the 10 unflagged first-audit steps labelled waste,
  the per-file rule flags 5 (SWE-bench L036, L155; SWE-rebench L044, L160, L165). It flags none of
  the steps labelled not waste. The estimated recall rises from 0.56 to about 0.78 on SWE-bench and
  from 0.42 to about 0.71 on SWE-rebench. These counts are small.
- **Conclusions do not move.** With the per-file rule, every same-task AUROC stays within 0.01 of
  the main definition (table above).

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
| waste rate | 0.585 | 0.651 | **0.520 [0.500, 0.540]** |
| # wasted actions | 0.602 | 0.642 | 0.494 |
| format-error rate | 0.556 | 0.622 | 0.509 |
| exact-repeat rate | 0.543 | 0.554 | 0.506 |
| redundant-view rate | 0.541 | 0.523 | 0.488 |
| log(#steps) | 0.562 | 0.520 | **0.447 [0.423, 0.467]** |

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
| 1% of resolved runs | +3.3 pts | [+1.0, +7.0] |
| 2% of resolved runs | +3.9 pts | [+0.3, +7.5] |
| 3% of resolved runs | +3.5 pts | [−1.3, +7.1] |
| 0.5% of pass@5 | +2.8 pts | [−1.8, +9.1] |
| 1% of pass@5 | +4.6 pts | [−1.3, +8.9] |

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
| Same task, same model | **0.527 [0.500, 0.552]** |

  For log #steps, same model and task: 0.487 [0.463, 0.511].
- **Conditional logit** (config × task strata): nothing significant. Waste rate gives an odds ratio
  of 1.08 (p = 0.43). Every waste type is n.s.; format errors give 0.91 (p = 0.49).
- **Early warning:** 0.49–0.55 at k = 5–30.
- **Stop rule vs step cap** (`results/rebench_ml_stop_bootstrap.json`):

| Matched loss | Difference | 95% CI |
|---|---|---|
| 1% of resolved runs | +0.5 pts | [−2.2, +4.2] |
| 2% of resolved runs | +0.8 pts | [−3.9, +5.2] |
| 0.5% of pass@5 | −1.0 pts | [−6.3, +2.4] |
| 2% of pass@5 | −4.4 pts | [−10.0, +0.8] |

  (Corrected. The earlier +5.9 [+2.7, +8.7] at 1% was an interpolation artifact; see Bottom
  line 5.)

### Replication 3: agentic CLIs (Claude Code, Codex CLI, Cursor CLI, Junie)
- **Data:** the same SWE-rebench release, but the vendors' own agent CLIs instead of the common
  scaffold. Each config runs each task 5 times.
  - Python (`python_spring2026`): **8 configs × 110 tasks = 3,080 runs, 124k actions**.
    - Claude Code: Claude Opus 4.7, plus Claude Opus 4.8 at four effort levels (low, medium,
      high, xhigh).
    - Codex CLI: GPT-5.5.
    - Cursor CLI: Composer 2.5.
    - Junie: Claude Opus 4.8.
  - Multilingual (`multilingual_2026_07`): **Claude Code, Codex and Cursor × 111 tasks × 5 =
    1,665 runs, 81k actions**.
  - CLI runs are much more consistent than common-scaffold runs: only 184 of 880 groups (Python)
    and 96 of 333 (multilingual) have mixed outcomes.
  - Converted by `src/drw/cli.py` (`scripts/build_cli.py`), labelled by the same six detectors and
    analysed by the same script (`scripts/analyze_rebench.py data results cli|cli_ml`).
- **How the CLI traces map onto the detectors** (all logged in `docs/decisions.md`):
  - Each tool call is one action. Shell commands keep their text. Other tools become
    `@Tool {sorted JSON input}`, so an exact repeat means the same tool with the same arguments.
  - Reads (Read, `read`, Junie "Opened file") count as views. For the redundancy rule, a read of
    lines a–b counts as seeing those lines.
  - Format error = a call the harness rejected: Claude Code `<tool_use_error>`, Cursor
    `{"error": …}`. Codex and Junie expose no such rejections.
  - Timeout = exit code 124/137/143 or a timeout marker. Overflow = output truncated by the tool.
  - Junie logs only step summaries, with no outputs or exit codes. Repeated errors and overflow
    cannot fire there, so its waste rate is a stronger lower bound than the others'.
  - Codex and Cursor report no cost, so dollar figures cover Claude Code and Junie only.
- **Prevalence:** CLIs waste less than the common scaffold. **3.2% of actions (Python) and 6.6%
  (multilingual)**, vs 7.9% and 10.5%.
  - Direct cost: $36 of the $3,386 paid by Claude Code and Junie (2.0% of spend per run on
    average; upper bound 3.8%).
  - Per config (`results/cli_per_config.csv`):
    - Junie: 0.3%.
    - Claude Opus 4.8: 1.2% (xhigh) to 7.7% (low).
    - Codex: 3.7%, almost all redundant reads.
    - Cursor: 6.0%, mainly rejected calls and truncated grep/read output.
  - Config-level ρ (resolve rate vs waste) = −0.69 (p = 0.06, 8 configs).
  - **Within one model, effort level moves waste and success together.** Opus 4.8 under Claude
    Code, from low to xhigh:

    | Effort | Waste | Resolved |
    |---|---|---|
    | low | 7.7% | 53.6% |
    | medium | 2.3% | 55.9% |
    | high | 2.1% | 58.6% |
    | xhigh | 1.2% | 63.2% |

- **Waste is concentrated in runaway loops.** The top 1% of runs hold 22% (Python) and 33%
  (multilingual) of all wasted actions.
  - The biggest pattern is a CLI-specific one. While a background test hangs, Claude Code issues the
    no-op `true` hundreds of times instead of waiting (532 in one run). This happens in 10
    multilingual runs, of which 2 were resolved.
  - One Opus 4.8 low-effort run re-ran the same pytest command 205 times and the same process scan
    188 times.
- **Same-model, same-task AUROC for failure** (`results/cli_results.json`,
  `results/cli_ml_results.json`):

| Signal | Python: pooled | Python: same task, any config | Python: same task, same config | Multilingual: same task, same config |
|---|---|---|---|---|
| waste rate | 0.527 | 0.533 | **0.483 [0.441, 0.521]** | **0.501 [0.453, 0.548]** |
| log(#steps) | 0.568 | 0.506 | 0.477 [0.421, 0.524] | 0.499 [0.438, 0.564] |

  - Without overflow: 0.476 [0.44, 0.51] (Python) and 0.478 [0.43, 0.53] (multilingual).
  - With only the four validated types: 0.486 and 0.472 (`results/waste_sensitivity.json`).
- **Conditional logit** (config × task strata; 742 and 480 runs): nothing significant. Waste rate
  gives an odds ratio of 0.95 (p = 0.64) on Python and 1.14 (p = 0.49) on multilingual. Every type
  is n.s., format errors included (0.88 and 0.97).
- **Early warning:** 0.51–0.57 for waste at k = 5–30 on Python test tasks, and 0.48–0.49 on
  multilingual. Pair counts are small (74–205).
- **Stop rule vs step cap** (`results/cli_stop_bootstrap.json`, `results/cli_ml_stop_bootstrap.json`):

| Matched loss | Python | Multilingual |
|---|---|---|
| 1% of resolved runs | +6.8 pts [+1.8, +15.1] | −5.3 pts [−15.5, +2.4] |
| 2% of resolved runs | +10.5 pts [+4.1, +16.8] | −3.2 pts [−12.9, +4.4] |
| 1% of pass@5 | +17.8 pts [+0.2, +24.6] | +3.0 pts [−11.2, +18.8] |

  On Python, the rule saves 13.8% of compute at 2% of resolved runs lost, against 3.3% for a cap.
  The rule pays off where waste comes in runaway loops that a cap cuts only late. On multilingual,
  with fewer configs and long, legitimately busy Cursor and Claude Code runs, it does not beat a
  cap.

![cli same model](../results/fig_cli_same_model.png)
![cli stop rule](../results/fig_cli_stop_rule.png)

### Replication 4: Terminal-Bench 2.0 (terminal tasks, Terminus-2 scaffold)
- **Data:** the Terminal-Bench 2.0 leaderboard (`harborframework/terminal-bench-2-leaderboard` on
  HuggingFace, pinned in `data/tb2_commit.txt`). It covers 76 submissions; we use the 8 that share
  one scaffold, Terminus-2, so that only the model varies: Claude Opus 4.6, GPT-5.3-Codex, GLM-5,
  GLM-4.7, Kimi K2.5, MiniMax M2.5, DeepSeek V3.2 and an RL-tuned GPT-OSS-20B.
  - Each model ran each of 89 tasks 5 times: **3,507 runs, 87.7k agent turns**. 242 of 712
    (model, task) groups have mixed outcomes.
  - The tasks are terminal work, not issue fixing: building software, configuring services,
    cracking a hash, running a VM, data processing. Resolve rate 45%.
  - Dropped: 13 trials with no trajectory and 37 that ended in infrastructure errors (sandbox,
    verifier or test-copy failures). Agent timeouts with no verifier run count as failures, as on
    the leaderboard. Counts in `data/tb2_dropped.csv`.
  - Downloaded by `scripts/download_tb2.py` (trajectories and results only, ~0.8 GB), converted by
    `src/drw/tb2.py` (`scripts/build_tb2.py`), and analysed by the unchanged scripts with tag
    `tb2` (outputs in `results/tb2/`).
- **How Terminus-2 maps onto the detectors.** Terminus-2 types keystrokes into a tmux shell, often
  several commands per turn, and sees one screen capture per turn, with no exit codes.
  - One turn = one action; its keystrokes joined form the command. Turns that only wait are
    actions the detectors never flag.
  - The capture is cleaned of harness headers, prompt lines that echo the command and heredoc
    echoes. When the harness sends the whole screen instead of new output, lines already on the
    previous screen are dropped.
  - Format error = a turn the harness could not parse ("Previous response had parsing errors").
  - Timeout = a command still running at the end of its turn, followed only by waiting, and then
    killed with C-c. This also catches a stuck terminal (an unclosed heredoc, a password prompt,
    a QEMU monitor). The launching turn and the wait turns are flagged.
  - Overflow = Terminus-2's own "output limited to N bytes" notice.
  - Failed command (for repeated_error) = the cleaned output matches an error pattern (traceback,
    `...Error:`, "command not found", "No such file or directory", and similar). This is a proxy.
  - **Spot-check** (32 flagged turns, `results/tb2/label_audit.md`, labelled by Claude): exact
    repeats 8/8 waste, redundant reads 7/8 (one unsure), timeouts 8/8, repeated errors 2/8. The
    weak detector is the same as on SWE-rebench; the `validated` variant drops it.
- **Prevalence: 11.8% of turns are wasted**, the highest of any dataset, and 65% of runs contain
  some waste. Format errors are 3.8% of turns, overflow 3.1%, timeouts 3.0%, repeated errors 0.9%,
  exact repeats 0.6% and redundant reads 0.6%.
  - Direct cost: 9.2% of a run's spend on average (upper bound 24%). Two models report dollars (Claude Opus 4.6
    and DeepSeek V3.2): $19 of $307 directly.
  - Per model (`results/tb2/tb2_per_config.csv`):

    | Model | Resolved | Waste | Main types |
    |---|---|---|---|
    | GPT-OSS-20B (RL) | 17.5% | 22.0% | format errors 11.8% |
    | GLM-4.7 | 34.4% | 8.5% | timeouts, overflow |
    | DeepSeek V3.2 | 39.6% | 9.9% | timeouts 5.6% |
    | MiniMax M2.5 | 42.4% | 12.4% | format errors 8.8% |
    | Kimi K2.5 | 43.4% | 11.4% | format errors 4.0% |
    | GLM-5 | 52.3% | 8.6% | exact repeats 2.3% |
    | Claude Opus 4.6 | 62.9% | 7.8% | overflow 4.0% |
    | GPT-5.3-Codex | 64.7% | 16.9% | overflow 9.7%, timeouts 6.3% |

  - **The capability–waste link is weaker here:** ρ = −0.29 (p = 0.49, 8 models). GPT-5.3-Codex is
    the strongest model and wastes 17% of turns, almost all of it truncated output and killed
    long-running commands. Those look like an aggressive working style, not confusion. Error-type
    waste alone (format errors, exact repeats, repeated errors, redundant reads) gives ρ = −0.64
    (p = 0.09).
- **Same-model, same-task result: the null replicates.** AUROC of waste rate for failure:

  | Comparison | AUROC |
  |---|---|
  | Pooled | 0.60 |
  | Same task, any model | 0.58 |
  | Same task, same model | **0.53 [0.49, 0.57]** |

  - Under every waste definition (`results/waste_sensitivity.json`, key `tb2`): all 0.526, no
    overflow 0.534 [0.502, 0.567], validated 0.527 [0.497, 0.557], per-file 0.523.
  - Conditional logit within (model, task): waste rate OR 1.31 per SD (p = 0.003); with run length
    in the model, 1.28 (p = 0.009). Format errors carry the only per-type signal (OR 1.23, p = 0.02).
    The size is like SWE-rebench's (1.25), and small: the AUROC stays at 0.53.
  - **Unlike on SWE-rebench, longer runs fail more within a (model, task)** (OR 1.70 per SD).
    Terminal-Bench has a wall-clock limit per task, and 27% of runs hit it, so a long run here is
    often one that ran out of time.
  - Early warning from the first k turns (test tasks): 0.51 at k = 5, 0.55 at k = 10 and 0.56 at
    k = 15, on 307, 240 and 172 pairs. At k = 20 and 30 it is 0.65 and 0.61, but only on 126 and 71
    pairs, after most runs have already ended.
- **Stop rule:** worse than a plain step cap at every loss level, by −9.5 [−20.4, −2.3] points at
  1% of resolved runs lost (`results/tb2/tb2_stop_bootstrap.json`). Pre-execution task skipping
  again saves the most (24.8%).

![tb2 same model](../results/tb2/fig_tb2_same_model.png)
![tb2 stop rule](../results/tb2/fig_tb2_stop_rule.png)

### Replication 5: Terminal-Bench 2.0, other harnesses
- **Data:** the other 68 Terminal-Bench 2.0 submissions use their own harnesses. 19 log a standard
  ATIF `trajectory.json` with tool calls; the rest log only a raw CLI transcript in a format of
  their own (Mux, Forge, OpenCode, Droid and others), which would need one parser each. Of the 19:
  - **Used (11 configs, 4,832 runs, 185k actions, 89 tasks × 5 attempts):** Claude Code (GLM-4.7,
    and WozCode with Claude Opus 4.6), Gemini CLI (Gemini 3.1 Pro), Judy (Claude Opus 4.6, Gemini 3.1
    Pro), NexAU (GPT-5.5), Wecode (GPT-5.5), vix (Claude Opus 4.7), and two tmux keystroke
    harnesses, Terminus-KIRA (Claude Opus 4.6, Gemini 3.1 Pro) and Meta-Harness (Claude Opus 4.6).
    Resolve rate 74%; 270 of 978 (config, task) groups have mixed outcomes.
  - **Excluded:**
    - Simple-Codex and Deep-Agents. Their trajectories are missing or empty for 22% and 16% of
      trials, and the missing ones are mostly failures: in Simple-Codex 63 failed vs 28 solved;
      in Deep-Agents, 70 agent timeouts. Keeping the rest would bias them. The rule (exclude a
      config above 10% missing) is in `scripts/build_tb2.py`; every other config is at or below 2%.
    - JJAgent: its model is "Multiple" and it ran two separate jobs.
    - CodeBrain: a non-ATIF event log.
    - hookele: no tool calls logged.
    - Gemini CLI on Gemini 3 Flash: different trajectory file.
  - Converted by `src/drw/tb2_tools.py` (tool-call harnesses) and `src/drw/tb2.py` (keystroke
    harnesses), built by `scripts/build_tb2.py data/raw_tb2 data harness`, analysed with tag
    `tb2h` (outputs in `results/tb2h/`).
- **How tool calls map onto the detectors.** One tool call is one action, as for the SWE-rebench
  CLIs.
  - Exit codes come from each harness's own marker, for example `Exit code N` (Claude Code),
    `Exit Code: N` (Gemini CLI, NexAU), `<exit_code>N</exit_code>` (Judy) and `[exit code: N]`
    (vix).
  - Format error = the harness rejected the call (`<tool_use_error>`, `ToolRuntimeError`, invalid
    arguments).
  - Timeout = the harness's own timeout on an executed command, or a command reported still
    running that the agent then killed. An expired wait is not a timeout.
  - Calls logged with no arguments and no result (Wecode's web searches) are not compared for
    repeats.
  - **Spot-check** (`results/tb2h/label_audit.md`, Claude): format errors 6/6 waste, exact repeats
    5/6, redundant reads 6/6. It found two bugs, now fixed: expired waits counted as timeouts, and a
    NexAU error trailer that gave every failure the same signature. After the fixes, timeouts are
    6/6; repeated errors are 2/12, weak as everywhere else.
- **Prevalence: 5.1% of actions wasted**, 3.4% of spend per run directly (upper bound 6.6%); 43%
  of runs contain some waste. Three configs report dollars: $143 of $2,036 directly. Timeouts are
  the largest type (2.4% of actions, almost all in the two keystroke harnesses), then exact repeats
  (1.2%).
  - Per config (`results/tb2h/tb2h_per_config.csv`):

    | Config | Model | Resolved | Waste |
    |---|---|---|---|
    | Claude Code | GLM-4.7 | 33.8% | 6.3% |
    | Gemini CLI | Gemini 3.1 Pro | 62.1% | 5.3% |
    | WozCode (Claude Code) | Claude Opus 4.6 | 68.3% | 2.9% |
    | Judy | Claude Opus 4.6 | 72.9% | 2.9% |
    | Terminus-KIRA | Gemini 3.1 Pro | 74.8% | 3.7% |
    | Terminus-KIRA | Claude Opus 4.6 | 74.9% | 7.7% |
    | Meta-Harness | Claude Opus 4.6 | 76.4% | 10.6% |
    | Judy | Gemini 3.1 Pro | 81.0% | 5.3% |
    | NexAU | GPT-5.5 | 85.3% | 1.3% |
    | Wecode | GPT-5.5 | 89.1% | 2.2% |
    | vix | Claude Opus 4.7 | 90.9% | 1.0% |

  - Config-level ρ (resolve rate vs waste) = −0.53 (p = 0.10, 11 configs).
  - **Same model, different harness.** Claude Opus 4.6 appears in five harnesses (counting
    Terminus-2) and resolves 62.9–76.4%, while its waste ranges from 2.9% to 10.6%. Gemini 3.1 Pro
    spans 62.1–81.0% across three. The harness moves success by 13–19 points, and waste does not
    track it: the two highest-resolving Opus 4.6 harnesses (Terminus-KIRA, Meta-Harness) waste the
    most, mostly through killed long commands in the tmux shell.
- **Same-model, same-task result: the null replicates again.** AUROC of waste rate for failure:

  | Comparison | AUROC |
  |---|---|
  | Pooled | 0.58 |
  | Same task, any config | 0.57 |
  | Same task, same config | **0.53 [0.50, 0.57]** |

  - Under every waste definition (`results/waste_sensitivity.json`, key `tb2h`): 0.52–0.53. The
    `validated` variant gives 0.534 [0.504, 0.563], the only CI here that excludes 0.5, and still
    a tiny effect.
  - Conditional logit: waste rate OR 1.22 per SD (p = 0.02), driven by timeouts (OR 1.28,
    p = 0.007). Run length carries nothing within a (config, task) here (OR 0.96).
  - Early warning from the first k actions (test tasks): 0.50–0.52 for k = 5 to 30.
- **Stop rule:** no better than a step cap. −2.0 [−11.3, +2.8] points at 1% of resolved runs lost,
  −7.7 [−14.2, −0.8] at 5%. The within-task part is +0.9 [−0.7, +3.2]. Pre-execution task skipping
  saves 9.5% at 1% loss.

### Where the stop rule's gain comes from

`scripts/stop_decomposition.py` (`results/stop_decomposition.json`) works on test tasks at matched
shares of resolved runs lost, with 500 task-bootstrap replicates. It compares:
- the waste rule;
- the same rule with its stop points **shuffled among the 5 attempts of each (config, task)**. This
  keeps everything the rule knows about the group and removes any within-group link to the
  outcome;
- a plain step cap;
- two **pre-execution** policies that skip whole runs:
  - *skip_task* predicts failure from the task's resolve rate under the other configs and the
    config's resolve rate on dev tasks. It is deployable on a leaderboard-style setup.
  - *skip_oracle* uses the run's siblings' outcomes. It is not deployable.

Compute saved at 1% of resolved runs lost (points):

| Dataset | Waste rule | Step cap | Gain over cap | Between-task part | Within-task part | Pre-execution skip (deployable) |
|---|---|---|---|---|---|---|
| SWE-rebench Python | 6.7 | 3.4 | +3.3 [+0.2, +6.9] | +2.0 [−0.6, +6.0] | +1.2 [−0.2, +2.9] | **36.1** |
| SWE-rebench multilingual | 4.6 | 4.1 | +0.5 [−2.1, +4.6] | −0.6 [−3.4, +4.0] | +1.1 [−1.6, +3.1] | **24.6** |
| CLIs Python | 8.6 | 1.8 | +6.8 [+1.6, +14.4] | +5.6 [+0.6, +13.8] | +1.2 [−1.2, +3.8] | **25.8** |
| CLIs multilingual | 1.9 | 7.2 | −5.3 [−16.0, +2.6] | −4.9 [−17.1, +4.0] | −0.4 [−11.2, +8.5] | **25.3** |
| Terminal-Bench 2.0 | 11.1 | 20.5 | −9.5 [−20.4, −2.3] | −11.1 [−28.7, −0.7] | +1.7 [−5.5, +11.1] | **24.8** |
| Terminal-Bench 2.0, other harnesses | 3.6 | 5.6 | −2.0 [−11.8, +2.7] | −2.9 [−13.0, +1.4] | +0.9 [−0.7, +3.2] | **9.5** |

- The within-task part is at most about 1.5 points at every loss level on the SWE-style datasets
  (up to 3.8 on Terminal-Bench 2.0, with wide CIs), and its CI always includes zero. Terminal-Bench
  numbers are in `results/tb2/stop_decomposition.json` and `results/tb2h/stop_decomposition.json`.
- Pre-execution skipping beats the waste rule by 13–30 points. The difference is significant on
  both SWE-rebench sets; on the CLIs the CI upper bound is near zero.

This is the pattern arXiv 2610.35971 reports for learned stopping monitors. **Waste as a stop
signal mostly identifies hard (config, task) pairs, which can be found more cheaply before running
anything.**

### Reading the six together
Across six datasets, two benchmark families and 15 different agent harnesses (including vendor CLIs that waste far less than the common scaffold), run-to-run variation in waste within one model says little about which
attempt fails. The partial exception is format errors: an attempt that keeps failing to issue valid actions is more likely to
fail. That effect is larger where a scaffold version makes format errors common (the SWE-bench v1
text-action attempts). Behaviours that look like "spinning" (repeats, re-reading, repeating an
error) don't separate a model's failed attempts from its successful ones.

## Waste is a property of the agent, not of the run (the paper's claim)

Adopted framing (`docs/positioning.md`). Code: `scripts/agent_experiments.py` and
`scripts/agent_level.py`. Outputs: `results/agent_level/` (`variance_components.json`,
`within_config_task_share.json`, `benchmark_factor.json`, `agent_changes.csv`,
`agent_changes_summary.json`, `agent_level.json`, `fig_variance_components.png`,
`fig_agent_changes.png`).

**Variance components.** Random-effects ANOVA on balanced subsets, with half-sample 95% intervals.
Waste is rank-transformed to resist outliers.

| Dataset | Waste: config | Waste: task | Pass/fail: config | Pass/fail: task |
|---|---|---|---|---|
| SWE-bench Verified | 0.36 [0.24, 0.47] | 0.06 [0.03, 0.08] | 0.06 | 0.51 |
| SWE-rebench | 0.47 [0.31, 0.63] | 0.04 [0.01, 0.07] | 0.06 | 0.47 |
| SWE-rebench multilingual | 0.65 [0.38, 0.93] | 0.03 [0.00, 0.07] | 0.10 | 0.37 |
| Vendor CLIs | 0.23 [0.00, 0.47] | 0.06 [0.00, 0.17] | 0.00 | 0.62 |
| Vendor CLIs multilingual | 0.67 [0.10, 1.00] | 0.01 [0.00, 0.06] | 0.01 | 0.52 |
| TB2 Terminus-2 | 0.16 [0.00, 0.36] | 0.19 [0.06, 0.31] | 0.07 | 0.46 |
| TB2 harnesses | 0.17 [0.01, 0.32] | 0.10 [0.01, 0.18] | 0.13 | 0.24 |

What else holds:
- **Difficulty invariance.** On SWE-rebench, hard tasks resolve at 14% and easy ones at 76%, yet
  waste is 7.7% vs 7.6%. Config waste ranks agree across the two halves (ρ = 0.97–0.995 on SWE
  data). Under v2 and the two high-precision rules (`scripts/difficulty_v2.py`), hard tasks
  waste a little more on SWE-bench Verified, TB2 Terminus-2, CLI multilingual and OpenHands
  (ρ of task ease with agent-adjusted waste −0.15 to −0.40), but the hard−easy gap is at most
  0.3 SD of agent mean waste everywhere except v1 on TB2 (0.65). "Invariance" is therefore
  approximate: difficulty is a minor, not zero, driver.
- **Reliability.** Split-half reliability of config waste is 0.98–0.99 on SWE data.
- **Within one agent,** tasks explain 0.25–0.45 of waste variance (0.62–0.80 for pass/fail). Which
  tasks trigger waste differs by agent, so the shared task effect is small.
- **Against 2611.07238** (pooled over six datasets, with benchmark as a factor; a benchmark is a
  task family): model explains 0.45 of waste variance, benchmark 0.002 and task within benchmark
  0.03. Across 71 configs, waste and resolve rate are linked (ρ = −0.69). The link is negative within
  each of the 6 datasets, and −0.72 across 35 models once configs are collapsed by model.
- **Placebo.** Two independent runs of the same agent (MiMo-V2.5-Pro, same scaffold) differ by 0.1
  points of waste [−0.8, +0.5]. The same model through a different API provider (DeepSeek V4 Pro,
  OpenRouter) differs by 1.1 points.
- **Length control.** Removing log run length leaves config dominant (SWE-rebench rank shares 0.43
  vs 0.05).
- **Changing the agent moves its waste.** In 31 of 43 same-task config pairs (effort level, model
  upgrade or scaffold swap), waste changes significantly. Effort moves waste, in a direction
  that depends on the model: down along the Opus 4.8 ladder (6 of the 7 pairs), up for GPT-5.5
  medium → xhigh (+0.75 points [0.41, 1.11]). Resolve rises in both. Scaffold swaps move waste both ways, with no consistent link to
  success.

- **Recall ceiling** (`scripts/recall_ceiling.py`, `results/agent_level/recall_ceiling.json`):
  with true counts T = detected/recall and detection ~ Binomial(T, recall), the within-(config,
  task) correlation of detected with true waste rate is 0.745 / 0.781 / 0.819 at recall 0.2 / 0.32
  / 0.45. Disattenuating the pooled v2 upper bound (0.526) under a binormal model gives a true
  within-group AUROC of at most 0.535 / 0.533 / 0.531. Assumes misses are at random among wasted
  steps. Support: the 20 missed wasted steps in the held-out v2:none stratum (of 150) are
  overlapping re-reads/searches 8, reruns on an unchanged state 5, non-actions 4, repeated failed
  edits 3, all within the detector families. Waste of other kinds (wrong approach) is not covered.
- **Agent changes under v2** (`scripts/agent_changes_v2.py`, `results/agent_level/agent_changes_v2.json`):
  significant pairs 31/43 (v1), 29/43 (v2 final), 32/43 (high-precision rules). Model upgrades
  8/10, 8/10, 9/10; scaffold swaps 18/26, 20/26, 20/26; effort 5/7, 1/7, 3/7. Effort effects are
  all under one point; the Opus 4.8 ladder keeps negative point estimates under every definition.
  Placebo replicate (MiMo-V2.5-Pro twice) stays null under all three; the provider pair stays
  significant under all three.
- **Learned monitors (N1)** (`scripts/learned_monitor.py`, `results/learned_monitor/summary.json`;
  design pre-specified in decisions.md): ~60 prefix features; 5-fold task-grouped CV.
  Within-(agent, task) pooled over 7 datasets:
  - k = 10: M1 0.496 [0.486, 0.505], M2 0.498, M3 (within-pair trained) 0.496, M4 (centred on
    parallel attempts) 0.495.
  - k = 20 (primary): M1 0.496 [0.487, 0.506], M2 0.496, M3 0.503 [0.493, 0.513], M4 0.500.
  - Full run: 0.548–0.572, driven by TB2 (0.67) and OpenHands (0.58).
  - Pooled AUROC at k = 20 is 0.52–0.65.
  - *Post-hoc full-run diagnostic* (`learned_monitor_fullrun_diag.py`, `fullrun_diag.json`):
    dropping end-of-run features leaves 0.567; restricting to normally finished runs gives 0.517
    [0.505, 0.530] (M1) and 0.529 [0.518, 0.540] (M3). The excess is abnormal termination.
  - *Positive control* (`learned_monitor_power.py`, `power.json`): err_share jittered for all runs,
    then shifted by delta SD for failed runs. Planted alone → M1 recovered: 0.495 → 0.496 (delta 0),
    0.515 → 0.503, 0.536 → 0.520, 0.577 → 0.568. (A first version without jitter leaked through
    err_share's discrete grid, giving 0.999; fixed.)
- **Order-aware monitors (N1b)** (`scripts/sequence_monitor.py`,
  `results/learned_monitor/sequence_summary.json`, `sequence.log`; pre-specified): k × 16 ordered
  per-step inputs and hashed (kind, error) bigrams/trigrams. Within-(agent, task) pooled:
  k = 20 (primary) S1 GBM-sequence 0.504 [0.495, 0.513], S2 MLP 0.502 [0.492, 0.511], S3 GBM-ngram
  0.491 [0.481, 0.500], S4 pairwise-ngram 0.503 [0.493, 0.512]; k = 10 0.497–0.507. Per-dataset
  within values 0.42–0.60 on small datasets (TB2 S1 0.60 at k = 20 on 1,431 runs), 0.49–0.52 on
  SWE-rebench and OpenHands. Pooled AUROC 0.47–0.63.
- **LLM-judge monitor (N2)** (`scripts/build_llm_judge.py`, `scripts/score_llm_judge.py`,
  `results/llm_judge/` packets, key, labels, `scores.json`; pre-specified): SWE-rebench runs alive at
  step 20; 25 chunks judged by Claude subagents (default effort); 450/450 labelled, p_fail mean 55,
  SD 14.5, range 15–85. Within-pair (150 mixed pairs, judged by different judges) 0.523 [0.453,
  0.593]; pooled on 150 uniform runs 0.617 [0.524, 0.708]. Same runs: M1 k = 20 0.513 / 0.568;
  waste rate at k = 20 0.490 / 0.497. Deviation from spec: observations clipped to 500 chars, not
  700, after the packet bug fix (the first build showed the scaffold system prompt instead of the
  issue). Judging ran in two batches because of a rate limit (19 chunks, then 6); same instructions.
- **LLM-judge replication on Terminal-Bench (N2b)** (`scripts/build_llm_judge_tb2.py`,
  `scripts/score_llm_judge_tb2.py`, `results/llm_judge_tb2/`; pre-specified): tb2 + tb2h runs alive
  after 10 steps, 120 mixed pairs + 120 uniform (360 runs, 20 chunks). Task text is the canonical
  Terminus-2 "Task Description" for every run of a task (some harnesses prepend identifying
  preambles); control characters stripped. Within-pair 0.517 [0.433, 0.604] (tb2 0.579 on 57
  pairs, tb2h 0.460 on 63); pooled uniform 0.816 [0.740, 0.884]. Same runs: M1 k = 10 0.500 /
  0.810; waste rate k = 10 0.525 / 0.572. Three judges hit a rate limit; their files were complete
  except one run (T227), which the same judge added afterwards.
- **Pooled run-level null** (`scripts/run_level_null.py`, `results/agent_level/run_level_null.json`):
  within-(agent, task) AUROC pooled over 7 datasets with a (dataset, task) cluster bootstrap is
  0.505 [0.494, 0.514] (v1) and 0.515 [0.504, 0.526] (v2). Per agent (62 with ≥20 mixed groups):
  5 (v1) and 4 (v2) significant at p < 0.05, about 3 expected by chance, in both directions.
  log(steps) gives 0.54 [0.527, 0.552] and 10 of 62 agents (5 each direction; 0.447 on SWE-rebench,
  0.557 on OpenHands, so the direction flips by benchmark). The v2 wasted-step count gives 0.525
  [0.514, 0.535]; the v2 rate with log length partialled out gives 0.510 [0.498, 0.520], so the
  small v2 excess over 0.5 is run length.
- **v2 detectors, held-out** (`results/labelling_v2/README.md`): on 314 fresh steps, precision
  0.79 (v1) → 0.87 (v2 as specified) → 0.91 (v2 final, optimistic); recall stays about 0.3.
  With v2, agent 0.18–0.75 vs task 0.01–0.06 on every multi-config dataset (Terminal-Bench 0.40 vs
  0.05). Within-(agent, task) AUROC is 0.47–0.52.
- **Second label pass** (`results/labelling_recheck/README.md`): 413 steps relabelled with full run
  context at higher reasoning effort. κ = 0.79 with the first pass. Only format errors (0.94) and
  exact repeats (1.00) keep high precision; timeouts drop to 0.32 and redundant views to 0.66.
  Recall is 0.25–0.36. Restricted to the two high-precision types, agent 0.16–0.77 vs task
  0.00–0.07 on every multi-config dataset (Terminal-Bench 0.45 vs 0.03). Within-(agent, task)
  AUROC is 0.47–0.53.
- **Pass/fail on the latent scale.** A logistic mixed model (crossed config, task and config ×
  task intercepts, variational Bayes; `scripts/latent_passfail.py`) gives task shares of 0.50–0.81
  and config shares of 0.01–0.16 on all 7 datasets, the same contrast as the 0/1 ANOVA.
- **Run-level signal needs same-task references and the full run** (`scripts/reference_signal.py`,
  `results/agent_level/reference_signal.json`). Within (config, task) groups, task-agnostic waste
  gives AUROC 0.48–0.53 on all 7 datasets. A complete run's similarity to the same group's
  successful vs failed runs beats a 200-draw permutation null on 6 of 7 (excess +0.06 to +0.16;
  leave-one-out scores have a null below 0.5, hence the calibration). After 10 or 20 steps the
  excess is ≤0.04 on 6 of 7. References from other tasks carry nothing except on TB2 Terminus-2
  (0.62). That exception comes from runs that hit the harness wall-clock limit: on normally
  completed runs it drops to 0.54.
- **Landscape** (`docs/landscape_protocol.md`, `results/landscape/coding.csv`): of 31 papers that
  evaluate run-level failure signals for LLM agents, 21 evaluate pooled across tasks and agents and
  5 within agent and task. Of those 5, the 3 with task-agnostic signals report nulls; the 2
  positives use same-task references. None reports waste per agent.

What did not hold or is limited:
- **Terminal-Bench is the limit.** Task and config × task matter as much as config, and waste rises
  on hard tasks (11.5% vs 8.6%). Without output_overflow flags (not waste per the audit), config
  leads task there too (0.23 vs 0.11). On the SWE sets it leads by 0.19–0.69 vs 0.01–0.05.
- **Ranking agents cheaply.** Waste on a few tasks does not reliably rank agents better than
  resolve rate on the same tasks.
- **Outliers.** On raw rates, two heavy-wasting configs inflate the SWE-rebench config share (0.62).
  Without them it is 0.25 [0.08, 0.43]; the task share stays at 0.04.

## Why the two literatures disagree: the signal fades as more is held fixed

Papers that find waste predicts failure pool runs across models and tasks (for example arXiv
2611.07238, 2602.11619). Papers that find it doesn't hold the task, and often the model, fixed
(2610.05572, 2610.35971). `scripts/control_levels.py` computes both kinds of number on the same
runs. It reports the waste-rate AUROC for failure at four levels: pooled; same model, any task;
same task, any model; same model, same task. Each is pair-weighted within groups with a 300-draw
task-cluster bootstrap (seed 0). Output: `results/extras/control_levels.json`,
`results/extras/fig_control_levels.png`.

| Dataset | Pooled | Same model, any task | Same task, any model | Same model, same task |
|---|---|---|---|---|
| SWE-bench Verified (36 models, 1 attempt) | 0.572 [0.560, 0.584] | 0.534 [0.518, 0.547] | 0.623 [0.610, 0.636] | – |
| SWE-rebench (28 configs × 5) | 0.585 [0.568, 0.606] | 0.519 [0.493, 0.542] | 0.651 [0.633, 0.673] | 0.520 [0.501, 0.544] |
| SWE-rebench multilingual (13 × 5) | 0.641 [0.617, 0.665] | 0.528 [0.502, 0.555] | 0.733 [0.705, 0.761] | 0.527 [0.500, 0.556] |
| Vendor CLIs, Python (8) | 0.527 [0.497, 0.556] | 0.523 [0.496, 0.553] | 0.532 [0.490, 0.574] | 0.483 [0.439, 0.527] |
| Vendor CLIs, multilingual (3) | 0.549 [0.517, 0.580] | 0.524 [0.489, 0.558] | 0.579 [0.508, 0.649] | 0.501 [0.456, 0.543] |
| Terminal-Bench 2.0, Terminus-2 (8) | 0.601 [0.559, 0.645] | 0.576 [0.526, 0.630] | 0.585 [0.551, 0.626] | 0.526 [0.486, 0.569] |
| Terminal-Bench 2.0, 11 harnesses | 0.583 [0.555, 0.623] | 0.549 [0.510, 0.585] | 0.572 [0.551, 0.595] | 0.530 [0.500, 0.571] |
| OpenHands corpus (1 model × ~10.6) | 0.494 [0.484, 0.503] | = pooled | 0.500 [0.488, 0.513] | 0.500 [0.489, 0.514] |

How to read it:
- **"Same task, any model" is the highest column.** On a fixed task, the run that fails is
  usually the weaker model's, and weaker models waste more. That is the capability–waste link
  (ρ = −0.84 on SWE-rebench), not a property of the run.
- **Holding the model fixed takes most of it away** (0.52–0.58), and **holding both fixed takes
  the rest** (0.48–0.53, every interval touches or covers 0.5).
- With one model (OpenHands), there is nothing to separate, and every level is at chance.
- So the two literatures measure different things. Pooled studies measure "waste marks weak
  models"; controlled studies measure "waste marks a model's bad attempt". Both are right. Waste is
  a trait of the model and scaffold, not a warning about the run in hand.
- Run length behaves differently: on the OpenHands corpus it keeps some within-task signal (0.557
  [0.540, 0.574]), because runs that hit the 100-iteration cap or the stuck-in-loop guard fail.

## Replication 6: the Nebius OpenHands corpus

This is the open trajectory corpus that one of the "it doesn't" papers builds on, so our detectors
can be checked on their data directly. Source: `nebius/SWE-rebench-openhands-trajectories`
(revision pinned in `data/openhands_commit.txt`). One model (Qwen3-Coder-480B-A35B) on OpenHands
v0.54, SWE-rebench tasks.

- **Conversion** (`src/drw/openhands.py`, `scripts/build_openhands.py`): one step per tool call.
  Bash exit codes come from the OpenHands footer. Editor views become `@view path [range]`.
  Rejected calls (bad or missing parameters) and replies with no tool call that OpenHands answers
  with "Please continue working" count as format errors. A soft timeout followed by empty waits
  and a C-c counts as a timeout. Runs that ended on an infrastructure error (80) are dropped; runs
  that submitted, hit max iterations or tripped `AgentStuckInLoopError` are kept.
- **Size:** 66,994 runs, 6,306 tasks, about 10.6 attempts per task, 4.31M steps, resolve rate
  48.0%. 1,736 tasks are mixed (some attempts pass, some fail), with 19,501 runs.
- **Label spot-check** (`results/oh/label_audit.md`, 6 flags per detector, by Claude, not a
  human): format errors, exact repeats, redundant views and timeouts are 6/6 waste. Repeated errors
  are 4/6, with the same digit-blurred-signature problem seen elsewhere.

Results (`results/oh/oh_results.json`):

| Measure | Value |
|---|---|
| Actions wasted | 5.0% (overflow 2.2, redundant view 1.4, format error 0.9, exact repeat 0.2, repeated error 0.2, timeout 0.2) |
| Runs with any waste | 92% |
| Cost share, direct / upper | 4.5% / 20.7% |
| Waste rate, resolved vs failed runs | 5.11% vs 4.97% |
| Same-task AUROC, waste rate | **0.500 [0.489, 0.514]** |
| Same-task AUROC, by type | format error 0.514, exact repeat 0.518, overflow 0.476, others 0.49–0.50 |
| Early warning (first 5–30 actions) | 0.49–0.51 |
| Conditional logit (same task), waste rate | OR 1.07 per SD (p = 0.003); 1.12 with length in the model |
| Conditional logit, length | OR 1.36 per SD (longer runs *fail* more here, unlike the leaderboard data) |
| Conditional logit by type | exact repeat 1.26 (p ≈ 1e-27), format error 1.10, overflow 0.88; others n.s. |
| Stop rule vs step cap, test split | +0.25 [+0.07, +0.44] pp of compute at 1% resolved runs lost; +1.15 pp at 5%; +2.3 [+0.7, +4.2] pp at 1% pass@5 lost |

What it adds:
- **The within-task null replicates on the corpus the controlled papers used**: 0.500, the
  tightest interval in the study because of the 10.6 attempts per task.
- **Exact repeats carry a small real signal** (OR 1.26 per SD) with this much data. With
  19,501 runs in mixed groups the logit detects effects that are invisible in AUROC (0.518). It is
  a weak effect, not a usable warning.
- **The stop rule's gain is statistically real but tiny**: at 1% loss it saves 0.83% of compute
  against 0.59% for a cap.
- **Extras** (`results/extras/trajectory_extras.json`, key `oh`): masking stale tool outputs
  would cut peak context by 17% on average (64% of runs by ≥10%), more than on the leaderboard
  data, because OpenHands keeps long clipped outputs in context. At the first point where a passing
  and a failing attempt diverge, waste is the same (3.9% vs 4.1%); failing attempts waste more only
  in the last tenth of the run (+1.9 points). The diversity model needs more than one config, so it
  is descriptive only here (mean action-signature similarity between attempts 0.36).

## Wasted tokens

`scripts/wasted_tokens.py` turns the waste labels into token counts. Outputs:
`results/wasted_tokens.json`, `results/wasted_tokens_per_config.csv`, and per-run numbers in
`data/wasted_tokens_runs.parquet`.

- **Exact (Terminal-Bench 2).** Most Harbor trajectories log each model call's input, cached and
  output tokens: 3,054 of 3,510 Terminus-2 runs and 3,524 of 4,841 other-harness runs. GLM-5,
  Claude Code/GLM-4.7, NexAU and Wecode log no per-call counts and are left out here. A wasted
  step is charged the tokens of the call that made it (direct). It is also charged the context it
  added, re-read by each later call until the context is summarised or truncated (carried; upper
  = direct + carried). Input tokens are normalised across harnesses that report cache hits
  differently.
- **Estimated (all other datasets).** These logs give token totals per run only. The run's input
  tokens are shared among steps by prompt characters, its output tokens by visible output
  characters. Totals come from the logged usage: all SWE-rebench and CLI runs, and 22 of 36
  SWE-bench Verified submissions. For the other 14 SWE-bench Verified submissions the totals come
  from the gpt-oss tokenizer (3.78 characters per token). That misses hidden reasoning tokens:
  where usage is logged, output runs at 1.07 visible characters per token. So those 14 are lower
  bounds in absolute tokens; their shares are less affected.
- **Check of the estimator against exact counts (Terminal-Bench, same runs).**
  - Per-run direct share: Spearman 0.99 on both sets; median absolute error 0.1 points.
  - Pooled direct tokens: estimate / exact = 1.01 (Terminus-2) and 1.09 (other harnesses).
  - Per-config means: Spearman 0.96 and 0.95.
  - The upper bound is less reliable: it overstates by 27% on Terminus-2, because it ignores
    context resets (gpt-oss-20b, with summarisation, goes from 0.31 to 1.0). Upper numbers for
    the estimated datasets should be read as loose.

| Dataset | Method | Tokens | Wasted, direct | Pooled share direct / upper | Mean per-run share direct / upper | Price-weighted per-run, direct / upper | Cached share of input |
|---|---|---|---|---|---|---|---|
| SWE-bench Verified | estimate | 14.7B | 1.65B | 11.2% / 28.4% | 7.2% / 25.5% | 7.6% / 22.6% | 52% |
| SWE-rebench | estimate | 63.5B | 4.57B | 7.2% / 14.0% | 7.5% / 13.7% | 7.9% / 13.8% | 43% |
| SWE-rebench multilingual | estimate | 59.4B | 5.20B | 8.8% / 19.3% | 8.3% / 16.9% | 8.7% / 17.0% | 48% |
| Vendor CLIs | estimate | 6.2B | 0.13B | 2.0% / 4.5% | 1.9% / 3.7% | 2.1% / 3.6% | 82% |
| Vendor CLIs, multilingual | estimate | 5.1B | 0.20B | 3.8% / 5.4% | 2.8% / 5.2% | 3.2% / 5.1% | 76% |
| Terminal-Bench, Terminus-2 | exact | 1.6B | 0.17B | 10.7% / 24.2% | 9.6% / 22.8% | 10.6% / 19.1% | 27% |
| Terminal-Bench, other harnesses | exact | 5.2B | 0.27B | 5.2% / 11.3% | 3.2% / 7.1% | 3.3% / 6.2% | 82% |

Price weights: uncached input 1, cached input 0.1, output 5.

- In total, about 12.2B of 156B tokens (7.8%) go directly to wasted actions.
- Per config, the direct share runs from 0.2% (Junie) and 0.6% (vix) to 38–57% for the weakest
  open models (qwen3.5-35b-a3b, deepseek-v3.2 on SWE-rebench). This follows the action-level
  ranking.
- Wasted output tokens are a larger share of output than wasted input is of input (Terminus-2:
  17.9% of output tokens). Wasted calls carry long reasoning, so on price the direct share is a
  little higher than on raw tokens.
- Prompt caching matters most for the carried part. Where 76–82% of input is cached (vendor CLIs,
  the other Terminal-Bench harnesses), the price-weighted upper bound sits only 1–3 points above
  direct.
- Caveat on Terminal-Bench: GPT-5.3-Codex under Terminus-2 reports very small input counts
  (server-side conversation state). Its input tokens are not comparable with other configs; its
  shares agree with the estimate (11.9% exact vs 12.2% estimated).

## Links to recent agent-trajectory work

Three analyses connect this study to recent work on failure attribution, credit assignment,
template collapse and context compression. The papers, checked on arXiv, are listed in
`docs/related_work.md`.
- Code: `scripts/trajectory_extras.py`.
- Outputs: `results/extras/` (`trajectory_extras.json`, `peak_context_per_config.csv`,
  `fig_waste_gap_by_position.png`).

### 1. How much can removing waste shrink the context? (cf. ACON, ICLR-compression)
Per run, from characters: the text each step adds to later prompts is the growth of the next prompt.
A context reset (summary or truncation) ends the carry.
- **mask:** each wasted step's output is replaced by a 150-character notice, which is what the
  planned intervention does.
- **drop:** wasted steps are removed entirely (an oracle bound).

| Dataset | Peak context, mask: mean / median | Total input, mask | Peak context, drop | Total input, drop | Runs with peak cut ≥10% (mask) |
|---|---|---|---|---|---|
| SWE-bench Verified | 12.0% / 3.9% | 13.9% | 16.3% | 23.3% | 43% |
| SWE-rebench | 4.7% / 1.4% | 4.6% | 8.0% | 13.1% | 11% |
| SWE-rebench multilingual | 5.7% / 1.5% | 5.6% | 9.8% | 15.6% | 16% |
| Vendor CLIs | 1.4% / 0.0% | 1.7% | 1.8% | 3.9% | 3% |
| Vendor CLIs, multilingual | 1.4% / 0.0% | 2.2% | 1.7% | 5.2% | 3% |
| Terminal-Bench, Terminus-2 | 7.7% / 0.3% | 8.7% | 14.5% | 21.6% | 29% |
| Terminal-Bench, other harnesses | 2.7% / 0.0% | 2.7% | 4.1% | 6.9% | 7% |

- Masking waste would cut peak context by 1–12% on average. Most of that comes from a minority of
  runs: the median is 0–4%.
- Even the oracle that drops every wasted step stays at 2–16%. ACON reports 26–54% peak-token
  reductions from learned compression of all history.
- So waste masking is a cheap but small lever. The intervention experiment should be judged against
  this ceiling, not against general-purpose compression.
- Reasoning removal (arXiv 2609.29875) is complementary. It drops old reasoning and keeps
  observations; masking drops repeated observations and keeps reasoning. Its "trajectory
  amplification" finding is why the effect of our intervention has to be measured live, not by
  offline replay.

### 2. When do failed attempts start to waste more? (cf. Who&When)
Within each (config, task) group with both outcomes, every failed attempt is paired with every
solved one.
- **Exact first divergence isn't usable.** Attempts rarely share a prefix: 63–78% of pairs differ
  at the very first command. Unlike tree rollouts (Tree-GRPO), independent attempts leave no
  common prefix to attribute from. The divergent step is not more often wasted in the failed
  attempt (gap −1.5 to +2.4 points).
- **Two coarser anchors** are used instead:

| Dataset | Pairs | Waste gap before the first edit (pts) | Waste gap after the first edit (pts) | Failed attempt never edits (gap, pts) | Gap, first 10% of run | Gap, last 10% of run |
|---|---|---|---|---|---|---|
| SWE-rebench | 4,625 | +0.4 [−0.2, +1.0] | **+0.8** [+0.4, +1.2] | **+1.4** [+0.4, +2.4] | +0.0 [−0.6, +0.7] | **+3.1** [+2.2, +4.2] |
| SWE-rebench multilingual | 2,684 | −0.1 [−0.6, +0.4] | +0.3 [−0.1, +0.8] | +0.5 [−0.3, +1.2] | −0.2 [−0.7, +0.4] | +0.5 [−0.4, +1.4] |
| Vendor CLIs | 654 | −0.0 [−0.8, +0.6] | +0.1 [−0.4, +0.5] | −0.1 [−1.3, +0.8] | +0.7 [−0.6, +2.1] | +0.1 [−1.5, +2.0] |
| Vendor CLIs, multilingual | 460 | +0.7 [−0.0, +1.6] | +0.3 [−0.3, +0.8] | 0.0 | +0.3 [−1.0, +1.7] | +1.2 [−0.3, +3.0] |
| Terminal-Bench, Terminus-2 | 1,154 | +1.1 [−0.9, +3.5] | +1.3 [−0.7, +3.1] | **+3.0** [+0.9, +5.5] | +1.8 [−0.7, +4.2] | +1.9 [−0.1, +4.3] |
| Terminal-Bench, other harnesses | 1,280 | +0.4 [−0.5, +1.3] | +0.6 [−0.2, +1.5] | **+2.7** [+0.8, +4.7] | +0.4 [−1.0, +1.8] | +0.5 [−0.9, +2.0] |

Gaps are failed minus solved, with 95% task-bootstrap CIs. The "never edits" gap is in percentage
points of attempts.

- Before the agent commits to a fix (its first edit), failed and solved attempts waste the same:
  no dataset shows a gap.
- Where a gap appears, it is late. On SWE-rebench it rises from 0.0 points in the first tenth of
  the run to 3.1 in the last tenth (`fig_waste_gap_by_position.png`).
- On Terminal-Bench the clearer difference is that failed attempts more often never edit anything
  (+2.7 to +3.0 points).
- Waste therefore looks like a symptom of an attempt that has already gone wrong, not an early
  decisive error. This fits Who&When's finding that step-level attribution is hard, and it
  explains why prefix-based early warning stays at chance (RQ3).

### 3. Are attempts collapsed, and does it matter? (cf. RAGEN-2)
Exact commands almost never repeat across attempts: Jaccard similarity is 0.04–0.10. Similarity
here uses action signatures instead (action kind plus the file names it touches): 0.28–0.42 between
a config's attempts on the same task.
- **Within-task similarity (RAGEN-2's "entropy" side).** It does not predict pass@5 once task
  difficulty (other configs' resolve rate), run length and config are controlled:
  - odds ratio per SD 0.82–1.26, every CI including 1;
  - without the length control the sign flips between datasets (SWE-rebench 0.81 [0.70, 0.93];
    Terminus-2 1.55 [1.07, 2.27]).
  - Groups with more solves are slightly *more* alike (OLS, three of six datasets). Attempts
    converge on the same files once the fix is found, so similarity follows success rather than
    collapse causing failure.
- **Cross-task proxy (RAGEN-2's "mutual information" side).** Compare how alike a config's
  attempts are on the same task versus on different tasks, using action-kind trigrams with no file
  names.
  - All configs are task-dependent: within 0.27–0.43, across 0.08–0.34.
  - Configs that are more task-dependent resolve more in SWE-rebench multilingual (Spearman 0.72,
    p = 0.006, 13 configs) and Terminus-2 (0.79, p = 0.02, 8 configs).
  - The link is absent elsewhere (−0.43 to 0.50, not significant), and within-task similarity alone
    is never significant.
- This is a weak, small-n echo of RAGEN-2's point that input-dependence matters more than
  diversity, seen in frozen models rather than during RL training. It is reported as suggestive.

### What this adds to the paper
The core claim is unchanged: waste is a model and harness trait, not a within-task predictor of
failure. The three analyses sharpen it:
- waste appears late in failed attempts, so it is a symptom (relevant to failure attribution and
  step-reward design);
- removing waste bounds context savings at 1–12% on average (relevant to compression);
- within-task diversity is not the issue; task-dependence may be (relevant to template collapse).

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
  flags, with a full-context second pass, not a human annotator. The second audit (CLI and
  per-file items) had no review pass. A human spot-check of `results/labelling/labels_reviewed.jsonl`
  and `results/labelling_cli/labels.jsonl` is the obvious next validation.
- **Scaffold versions.** Versions differ (v1 text actions vs v2 tool calls). v2 hides rejected
  replies, so its format-error counts come only from the scaffold's error messages.
- **Agent-CLI traces.** The CLI converters (`src/drw/cli.py`) map each vendor's tool events onto the
  same detectors. A second blind audit (173 steps) covers CLI steps. It found two timeout mapping
  bugs, which are now fixed, and confirmed precision for format errors, exact repeats and
  redundant reads. The CLI timeout stratum now has only one audited survivor. Junie logs no tool
  outputs and Codex logs no rejected calls, so their waste rates undercount by construction. CLI
  runs have few mixed-outcome groups (184 and 96), so their CIs are wide.
- **Terminal-Bench harness coverage.** Only 13 of 76 submissions are used: the others log
  formats that would each need a parser, and two were excluded for outcome-dependent missing
  trajectories. The 11 extra harnesses were converted by one generic mapper
  (`src/drw/tb2_tools.py`); its spot-check found and fixed two bugs.
- **Terminal-Bench traces.** Terminus-2 logs no exit codes, so "failed command" (and with it
  repeated_error) is inferred from error text, and its spot-check precision is 2/8. The timeout
  mapping (a command still running at the end of its turn, then killed) has no fixed limit behind
  it. The spot-check (32 turns) was done by Claude, not a human. Only the 8 Terminus-2 submissions
  are used; the other 68 use their own harnesses.
- **Literature.** The 35 closest papers were checked in full text on 2026-12-16
  (`docs/related_work.md`, queries in `results/lit/`). The search used arXiv only, so venue-only
  papers may be missing.
- **Cost proxy vs billing.** arXiv 2607.12161 shows that prompt caching can make billed cost diverge
  from token counts. Our character-based shares ignore caching.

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
# agentic CLIs (Claude Code, Codex, Cursor, Junie), same raw files:
uv run python scripts/build_cli.py data/raw_rebench data            # and: ... data ml
uv run python scripts/analyze_rebench.py data results cli           # and: ... cli_ml
uv run python scripts/rebench_stop_bootstrap.py data results cli    # and: ... cli_ml
# label audit (labels themselves are in results/labelling/)
uv run python scripts/sample_for_labelling.py data/raw data/raw_rebench results/labelling
uv run python scripts/score_labels.py
uv run python scripts/review_labels.py data/raw data/raw_rebench --scan
# second label audit (CLI + per-file redundancy); labels in results/labelling_cli/
uv run python scripts/build_redundancy_pf.py data/raw data/raw_rebench data
uv run python scripts/sample_cli_labelling.py data/raw data/raw_rebench results/labelling_cli
uv run python scripts/score_cli_labels.py
uv run python scripts/waste_sensitivity.py
# Terminal-Bench 2.0 (Terminus-2, 8 models): ~0.8 GB from HuggingFace
uv run python scripts/download_tb2.py
uv run python scripts/build_tb2.py data/raw_tb2 data
uv run python scripts/analyze_rebench.py data results/tb2 tb2
uv run python scripts/rebench_stop_bootstrap.py data results/tb2 tb2
uv run python scripts/stop_decomposition.py data results/tb2 tb2
# Terminal-Bench 2.0, 11 other harnesses (~3.6 GB more)
uv run python scripts/download_tb2.py "Terminus-KIRA__*" "Meta-Harness__*" "ClaudeCode__*" "WozCode__*" \
  "Gemini_CLI__Gemini-3.1-Pro-Preview" "Judy__*" "NexAU-AHE__*" "Simple-Codex__*" "Wecode__*" "Deep-Agents__*" "vix__*"
uv run python scripts/build_tb2.py data/raw_tb2 data harness
uv run python scripts/analyze_rebench.py data results/tb2h tb2h
uv run python scripts/rebench_stop_bootstrap.py data results/tb2h tb2h
uv run python scripts/stop_decomposition.py data results/tb2h tb2h
uv run python scripts/waste_sensitivity.py
# wasted tokens (exact on Terminal-Bench, estimated elsewhere; downloads the gpt-oss tokenizer)
uv run python scripts/wasted_tokens.py data results
# links to recent trajectory work: peak context, divergence, attempt diversity
uv run python scripts/trajectory_extras.py data results
# Nebius OpenHands corpus (~2 GB parquet, CC BY 4.0), pinned revision
uv run python -c "from huggingface_hub import snapshot_download as d; d('nebius/SWE-rebench-openhands-trajectories', repo_type='dataset', revision=open('data/openhands_commit.txt').read().strip(), local_dir='data/raw_openhands')"
uv run python scripts/build_openhands.py data/raw_openhands data
uv run python scripts/analyze_rebench.py data results/oh oh
uv run python scripts/rebench_stop_bootstrap.py data results/oh oh
uv run python scripts/sample_oh_audit.py
# agent-level analyses (the paper's claim)
uv run python scripts/agent_level.py data results
uv run python scripts/agent_experiments.py data results
uv run python scripts/reference_signal.py data results            # ~4 min
uv run python scripts/latent_passfail.py data results
# landscape: arXiv search, abstracts, rule prefilter (manual screen in results/landscape/included.txt)
uv run python scripts/landscape_search.py results/landscape/queries.txt results/landscape/seen.json
uv run python scripts/landscape_fetch_abstracts.py results/landscape/seen.json
uv run python scripts/landscape_screen.py results/landscape
# control-level fade (all eight datasets)
uv run python scripts/control_levels.py data results
# stop-rule decomposition and intervention groundwork
uv run python scripts/stop_decomposition.py data results
uv run python scripts/replay_interventions.py data/raw_rebench results --check
uv run python scripts/validate_rebench_eval.py data results 6 4   # needs Docker
```

## Suggested next steps

1. Have a human spot-check both label sets. If it confirms them, adopt the per-file redundancy
   rule and drop overflow from the main waste definition (neither changes the conclusions).
2. Run the pre-registered intervention experiment (`docs/methods_plan.md`, runbook in
   `docs/gpu_runbook.md`). The code and scorer are built and tested; it needs one GPU.
