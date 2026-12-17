# Positioning (2026-12-16, adopted)

## Why the old framing had to change

The old framing, "reconcile the two literatures", was not distinct enough. arXiv 2610.05572 already
makes the methodological point: pooled AUROC is dominated by cross-task pairs, and failure monitors
must be judged within task. Our control-level table restates their argument with more data.

The accepted ICML 2026 position papers (213 titles, `results/lit/icml2026_position_titles.txt`)
each state **one claim that no camp already owns**, often as "X is a property of Y, not Z", for
example:
- "Explanation Stability Is a Property of the Model–Method Pair, Not the Model"
- "Privacy Is a Claim, Not a Property of Synthetic Data"
- "Agentic Safety is an Epistemic Property, Not a Behavioral One"

## The claim

**Title:** *Position: Wasted Effort Is a Property of the Agent, Not of the Run*

**Thesis.**
- How much a coding agent wastes is set by the agent: the model, its scaffold and its effort
  setting.
- It barely follows task difficulty. Hard tasks get at most a little more waste: at most 0.3
  standard deviations of agent mean waste under v2 (`results/agent_level/difficulty_v2.json`).
- What is left at the level of a single run is noise around the agent's level, and that noise
  says nothing about whether the run will fail.
- Pass/fail is the mirror image: it is set mostly by the task.

**Prescriptions.**
1. Report waste per agent, next to resolve rate. It is a stable, difficulty-invariant efficiency
   measure.
2. Reduce it by changing the agent (model, scaffold, effort setting), which moves it, not by
   run-level monitors, which cannot use it.

**Wording to avoid.** Do not say "waste does not depend on the task". Within one agent, tasks still
explain about a third of waste variance. Which tasks trigger waste differs from agent to agent,
and it is not the hard ones (see "Within one agent" below).

## How it differs from each camp

| Camp | Their claim | Our relation |
|---|---|---|
| Pooled monitors (2608.03222, 2605.06455, 2602.11619) | Waste/behaviour predicts failure (AUROC up to 0.94) | Pooled across agents, waste mostly identifies *which agent*, and weaker agents fail more. That is the source of their signal. |
| Controlled null (2610.05572, 2610.35971) | Monitors are at chance within task; allocate across tasks instead | We agree at run level and replicate on their corpus (0.500 over 67k runs). We add *where* the signal goes: to the agent, where it is stable and actionable. |
| Waste cost (2611.07238) | Waste varies more across tasks than models; no waste–success trade-off across models | **Does not replicate on coding benchmarks.** Pooled over 6 datasets (3 task families) and 71 configs, model explains 0.45 of waste variance and task 0.04. Waste and resolve rate are linked across configs (ρ = −0.69, p = 3e-11), negative within each dataset and −0.72 across 35 models. |
| Waste cost (2609.30725) | Three inefficient behaviours cost 7–23% | Complementary; their "Claude Code is least wasteful" is an agent-level fact. |

## Evidence (`scripts/agent_experiments.py`, `scripts/agent_level.py`, `results/agent_level/`)

### 1. Variance components

Random-effects ANOVA on balanced subsets. Intervals come from half-sampling of configs and tasks.
Waste is rank-transformed so that two configs wasting 39–50% of actions cannot drive it.

| Dataset | Waste: config | Waste: task | Pass/fail: config | Pass/fail: task |
|---|---|---|---|---|
| SWE-bench Verified (36 configs, 1 attempt) | 0.36 [0.24, 0.47] | 0.06 [0.03, 0.08] | 0.06 | 0.51 |
| SWE-rebench (28 × 5) | 0.47 [0.31, 0.63] | 0.04 [0.01, 0.07] | 0.06 | 0.47 |
| SWE-rebench multilingual (13 × 5) | 0.65 [0.38, 0.93] | 0.03 [0.00, 0.07] | 0.10 | 0.37 |
| Vendor CLIs (8 × 2) | 0.23 [0.00, 0.47] | 0.06 [0.00, 0.17] | 0.00 | 0.62 |
| Vendor CLIs multilingual (3 × 5) | 0.67 [0.10, 1.00] | 0.01 [0.00, 0.06] | 0.01 | 0.52 |
| TB2 Terminus-2 (8 × 5) | 0.16 [0.00, 0.36] | 0.19 [0.06, 0.31] | 0.07 | 0.46 |
| TB2 harnesses (11 × 5) | 0.17 [0.01, 0.32] | 0.10 [0.01, 0.18] | 0.13 | 0.24 |

Notes on robustness:
- **Raw waste rates** give larger config shares on SWE-rebench (0.62) and multilingual (0.81),
  driven by the two heavy wasters.
- **Dropping configs that waste over 25% of actions** gives 0.25 [0.08, 0.43] and 0.54. The task
  share stays at 0.04 either way.
- **Attempt-to-attempt noise** is the other large part of waste variance (0.22–0.55). It is the
  "run" part, and it does not predict failure (same-model, same-task AUROC 0.48–0.53 on all 8
  datasets).

### 2. Within one agent

The task share against attempt noise, inside each config (median over configs;
`within_config_task_share.json`):

| | SWE-rebench | Multilingual | CLIs | TB2 | TB2 harnesses | OpenHands |
|---|---|---|---|---|---|---|
| Waste | 0.29 | 0.31 | 0.43 | 0.38 | 0.32 | 0.45 |
| Waste, error types only | 0.25 | 0.21 | 0.37 | 0.20 | 0.19 | 0.27 |
| Pass/fail | 0.67 | 0.62 | 0.71 | 0.63 | 0.61 | 0.80 |

- Tasks matter for waste inside an agent, but half as much as for success.
- Output clipping is the most task-driven part, because it depends on repository size.
- Across agents the shared task effect is tiny (0.01–0.06 on SWE data). So the tasks that make
  one agent waste are not the tasks that make another waste, and they are not the hard tasks.

### 3. Difficulty invariance

Split tasks into a hard and an easy half by mean resolve rate:

| Dataset | Resolve, hard vs easy | Waste, hard vs easy |
|---|---|---|
| SWE-rebench | 14% vs 76% | 7.7% vs 7.6% |
| SWE-bench Verified | 35% vs 92% | 8.7% vs 8.2% |
| TB2 (the exception) | | 11.5% vs 8.6% |

- Config waste ranks agree across the two halves (Spearman 0.97–0.995 on SWE data, 0.83–0.93
  elsewhere). On SWE data and CLIs they agree more than resolve ranks do (0.55–0.92); on
  Terminal-Bench, resolve ranks agree more (0.97 vs 0.93).
- Split-half reliability of config waste is 0.98–0.99 on SWE data.

### 4. The test against 2611.07238

All six multi-attempt datasets are pooled, with benchmark as a factor (`benchmark_factor.json`).
A benchmark is a task family: SWE-rebench Python, SWE-rebench multilingual or Terminal-Bench. A
task run under two scaffolds counts once. Share of variance explained:

| Factor | Waste | Pass/fail |
|---|---|---|
| Benchmark | 0.002 | 0.01 |
| Task within benchmark | 0.03 | 0.41 |
| Model | 0.45 | 0.09 |
| Config | 0.56 | 0.11 |

- **Waste–resolve link across configs:** ρ = −0.69 pooled. Within each dataset it ranges from
  −0.26 (TB2) to −0.96 (multilingual).
- **Model waste carries across languages** (SWE-rebench vs multilingual, 8 shared models,
  ρ = 0.95).
- **It does not carry to Terminal-Bench harnesses** (5 shared models, ρ = −0.10), where the
  scaffold differs. The unit is the agent (model + scaffold), not the model.
- **Caveat:** their 5 benchmarks span non-coding tasks and use an LLM-judged token measure, so
  this is "does not replicate on coding agents", not a refutation.

### 5. Changing the agent moves its waste

43 pairs of configs run on the same tasks that differ in one thing (`agent_changes.csv`,
`fig_agent_changes.png`):

| Change | Pairs | Waste moved significantly | Δwaste vs Δresolve |
|---|---|---|---|
| Effort level | 7 (two models) | 5 | Direction depends on the model; see below |
| Model upgrade, same scaffold | 10 | 8 | ρ = −0.37, n.s. |
| Scaffold or harness, same model | 26 | 18 | ρ = −0.21, n.s. |
| Placebo: same model, scaffold and effort, rerun | 2 | 1 | – |

- The true replicate, two independent leaderboard runs of MiMo-V2.5-Pro, differs by 0.1 points of
  waste (95% CI −0.8 to +0.5) and 0.2 points of resolve rate.
- The other pair is DeepSeek V4 Pro through DeepSeek's API versus OpenRouter. It differs by 1.1
  points [0.6, 1.8], so the serving provider counts as part of the agent.

- Median |Δwaste| is 1.3 points. Within a pair, the change differs between hard and easy tasks by
  only 0.9 points.
- **Big upgrades:**
  - DeepSeek V3.2 → V4 Pro: waste −42 points, resolve +40.
  - Qwen3.5 → 3.6 35B: waste −21, resolve +8.
  - GLM 4.7 → 5.1: waste −4.3, resolve +12.5.
- **Counterexample:** Opus 4.6 → 4.7 wastes 4.4 points more and resolves 5.3 more.
- Scaffold swaps move waste in both directions with no consistent link to success.
- **Effort moves waste, but its direction depends on the model.** Six of the seven effort pairs
  come from one ladder: Opus 4.8 in Claude Code, four levels. There, waste falls at every step up
  while resolve rises (low → xhigh: −1.0 points of waste, +9.5 of resolve). The seventh pair,
  GPT-5.5 in a SWE-agent-like scaffold, goes the other way on waste: medium → xhigh adds 0.75
  points [0.41, 1.11] while resolve rises 3.8 points. The pooled ρ = −0.86 is the Opus ladder
  plus one point. It is not evidence that effort generally lowers waste. What the effort pairs do
  show is that waste moves with a setting of the agent.

## Scope and what did not hold up

- **Scope.** The claim is strongest for fixed-scaffold, issue-fixing agents. On Terminal-Bench,
  task and config × task explain as much waste variance as config does, and waste rises on hard
  tasks. Stuck terminals depend on the task. Part of this comes from output_overflow flags, which
  the label audit showed are not waste. Without them, TB2 Terminus-2 shares become config 0.23 vs
  task 0.11 (from 0.16 vs 0.19), and TB2 harnesses 0.17 vs 0.07.
- **Dropped claim:** waste as a cheap substitute for resolve rate when ranking agents from a few
  tasks. It wins at 3–10 tasks on SWE-rebench and multilingual but loses on SWE-bench Verified and
  Terminal-Bench.
- **Effort ladder.** Its earlier headline (Opus 4.8, 7.7% → 1.2%) is step-weighted. Per-run means
  are 2.2% → 1.2%. Report both.

## Landscape analysis: how the field evaluates run-level failure signals

Protocol: `docs/landscape_protocol.md`. Data: `results/landscape/` (`coding.csv` lists all 31
papers). The pipeline ran 26 fixed arXiv queries plus the related-work pool (849 papers), a
rule-based prefilter (203) and a manual screen, leaving 31 papers that evaluate a run-level failure
signal for LLM agents.

| Unit of the main evaluation | Papers |
|---|---|
| Pooled across tasks (and agents) | 21 |
| Pooled, held-out tasks | 1 |
| Difficulty-stratified, or a task-level signal | 3 |
| Within task, any agent | 1 (2611.08285) |
| Within agent and task | 5 |

- **11 of the 31 have repeated attempts per task in their data. Only 5 use them** for a within
  agent-and-task test.
- **Of those 5, the 3 with task-agnostic signals find nothing:** behavioural counts, monitors,
  probes, verbalized confidence (2610.05572, 2610.35971, 2610.18614).
- **The 2 positive results both compare the run against other runs of the same task:**
  - 2602.19008: deviation from the canonical path of successful same-task runs;
  - 2610.19614: per-task discriminators trained on same-task rollouts.
- **None reports how its signal's level varies by agent.**
- **Reading:** the field mostly measures pooled discrimination, which on our data is mostly agent
  identification. Where it does test within agent and task, generic signals fail. Signal appears
  only with a task-specific reference, which a new task does not have (2608.03222 says so
  explicitly).

**Novelty update.** 2611.08285 ("Hard Issue, Weak Model, or Bad Run?") shows on SWE-bench Verified
(one attempt per model and issue) that predictors mostly reproduce issue difficulty and model
ability. Our "pooled signal = agent identification" overlaps with it, and it must be cited in the
"How is this new?" box. What we add:
- repeated attempts, so the run-level part can be measured;
- waste specifically, with its variance decomposition and difficulty invariance;
- the agent-change quasi-experiment;
- the reference-signal boundary below;
- the prescription to report waste per agent.

2611.41619 fits a variance partition of *ability* into model and scaffold, a methodological
precedent for our decomposition of *waste*.

## Reference-signal boundary (`scripts/reference_signal.py`, `results/agent_level/reference_signal.json`)

The landscape's two positive within-(agent, task) results both compare a run with other runs of the
same task. We test that on our data. Each run's score is its mean Jaccard similarity of coarse
action signatures to the same group's successful runs minus that to its failed runs,
leave-one-out. AUROC for failure is computed within (config, task) groups.

**Estimator check.** Leave-one-out scores are biased under the null. Shuffling outcomes within
groups gives AUROCs of 0.44–0.49, not 0.5 (a first, max-based score was worse: 0.30–0.44 on real
data). Same-agent signals are therefore reported against a 200-draw within-group permutation null.

| Dataset | Waste rate | Same agent, full run: observed / null / p | First 10 steps: excess over null | Other agents' runs | Other tasks (placebo) |
|---|---|---|---|---|---|
| SWE-rebench | 0.52 | 0.59 / 0.48 / <0.005 | +0.03 (p 0.06) | 0.63 | 0.51 |
| SWE-rebench multilingual | 0.53 | 0.56 / 0.49 / <0.005 | +0.01 | 0.58 | 0.50 |
| Vendor CLIs | 0.48 | 0.44 / 0.47 / 0.77 | +0.00 | 0.56 | 0.55 |
| Vendor CLIs multilingual | 0.50 | 0.61 / 0.47 / 0.01 | +0.11 (p 0.02, 96 groups) | 0.63 | 0.53 |
| TB2 Terminus-2 | 0.53 | 0.53 / 0.47 / 0.05 | −0.00 | 0.65 | **0.62** |
| TB2 harnesses | 0.53 | 0.59 / 0.48 / <0.005 | +0.04 | 0.56 | 0.51 |
| OpenHands corpus | 0.50 | 0.65 / 0.49 / <0.005 | +0.00 | — | 0.52 |

- **Task-agnostic waste carries no within-group signal anywhere** (0.48–0.53).
- **A complete run compared with same-task references does** (excess +0.06 to +0.16 on 6 of 7
  datasets). This replicates 2602.19008 and 2610.19614 on repeated-attempt data.
- **Early in the run it is gone.** After 10 or 20 steps the excess over null is ≤0.04 on 6 of 7
  datasets. The only exception is the smallest set (96 groups). So the signal is a description of
  how the run ended, not an early warning.
- **It needs references from the same task.** References from other tasks carry nothing, except
  on TB2 Terminus-2 (0.62). That exception is the harness wall-clock limit: 909 of the 968 runs
  that hit it fail, and "hit the limit" alone gives 0.65 within groups. On runs that completed
  normally, the placebo drops to 0.54 and other agents' references to 0.53 (from 0.65)
  (`completed_runs_only` in the JSON). Dropping abnormal endings also weakens the same-agent signal
  where they are common: TB2 harnesses 0.59 → 0.53, OpenHands 0.65 → 0.61. On the SWE-rebench and
  vendor-CLI sets nothing moves by more than 0.02. Part of the full-run signal is how the run
  ended, which is known only at the end.
- **Consequence for the position:** the only run-level signal we find requires solved runs of the
  same task and the full trajectory. A monitor on a new task, early in the run, has neither. What
  stays measurable and actionable is the agent's waste level.

## Review checks (2026-12-16)

Run before drafting:
1. **Benchmark grouping bug, fixed.** The first version treated each dataset as a benchmark. Vendor
   CLIs share tasks with SWE-rebench, so each such task counted twice. Fixing it lowers the task
   share of waste from 0.10 to 0.04 and the benchmark share from 0.05 to 0.002. The claim gets
   stronger.
2. **Detector definition.** Dropping output_overflow, which the audit found is not waste, leaves
   config ahead of task on every multi-config dataset (rank shares, `robust_rank_no_overflow`).
   Values: SWE-bench Verified 0.26 vs 0.04, SWE-rebench 0.49 vs 0.04, multilingual 0.69 vs 0.03,
   CLIs 0.19 vs 0.05, CLIs multilingual 0.59 vs 0.01, TB2 Terminus-2 0.23 vs 0.11, TB2 harnesses
   0.17 vs 0.07. The OpenHands task share falls from 0.45 to 0.29.
2b. **Length confound.** Waste rate correlates with log run length (r = 0.21–0.54). After removing
   length, config still dominates task on SWE data (rank shares 0.43 vs 0.05 on SWE-rebench, 0.56 vs
   0.06 multilingual).
3. **Balanced subsets.** The variance-component subsets drop tasks with missing attempts.
   - SWE-rebench keeps 99 of 110 tasks; the dropped ones look like the rest.
   - Terminal-Bench keeps 60 of 89 (Terminus-2) and 65 of 89 (harnesses). The dropped tasks are
     harder and waste more (Terminus-2: 36% vs 49% resolved, 12.0% vs 9.1% waste).
   - So the Terminal-Bench components describe its easier tasks. The unbalanced R² over all tasks
     (`agent_level.json`) gives the same picture: config 0.11, task 0.16.
4. **Placebo.** Two independent runs of the same agent give the same waste (MiMo pair above).
5. **Pass/fail is binary.** The ANOVA shares are on the 0/1 scale. A logistic mixed model with
   crossed config, task and config × task intercepts (variational Bayes, all runs,
   `scripts/latent_passfail.py`, `results/agent_level/latent_passfail.json`) gives latent-scale
   shares of task 0.50–0.81 and config 0.01–0.16. Values: SWE-bench Verified 0.68 / 0.10,
   SWE-rebench 0.65 / 0.14, multilingual 0.57 / 0.14, vendor CLIs 0.81 / 0.01, CLIs multilingual
   0.75 / 0.01, TB2 Terminus-2 0.59 / 0.14, TB2 harnesses 0.50 / 0.16. The mirror image with waste
   holds on the latent scale.
6. **Still not done:**
   - The detector labels were checked by Claude, not a person. A second pass over all 413 audited
     steps (full run context, higher reasoning effort, `results/labelling_recheck/`) agrees with
     the first at κ = 0.79. Format errors (0.94) and exact repeats (1.00) keep high precision, but
     timeouts (0.32) and redundant views (0.66) drop, and recall falls to 0.25–0.36. Restricted to
     the two high-precision types, the agent share of waste is 0.16–0.77 and the task share
     0.00–0.07 on every multi-config dataset, Terminal-Bench included. Within-(agent, task) AUROC is
     0.47–0.53. Improved v2 detectors, evaluated on a fresh held-out sample of 314 steps
     (`results/labelling_v2/`), raise precision to 0.87–0.91; recall stays about 0.3. Under v2
     the agent share is 0.18–0.75 and the task share 0.01–0.06 everywhere. A human check of a
     sample remains open.
   - Agent-change correlations use overlapping pairs and are descriptive.
   - The effort result rests on one model family plus GPT-5.5.
7. **Leave-one-out null bias** in the reference score: found by a permutation check and fixed by
   reporting excess over a permutation null (above).

## Paper structure (proposed)

1. **The disagreement:** pooled vs controlled papers, stated as a question about the unit of
   analysis.
2. **Claim and evidence:** variance components (main figure), difficulty invariance, reliability,
   and the agent-change quasi-experiment (second figure).
3. **Consequences:**
   - run-level null on all 8 datasets, including the OpenHands corpus;
   - early warning and stop rule fail, and their gain is between-task;
   - pooled AUROC is agent identification (control-level table).
4. **Alternative views:** 2611.07238 (tasks dominate), Terminal-Bench (task-dependent waste), and
   "waste could still help inside a run with a better detector" (label audit, recall about 0.5).
5. **Call to action:** report waste per agent with resolve rate; evaluate monitors within
   (agent, task); spend effort on the agent.
