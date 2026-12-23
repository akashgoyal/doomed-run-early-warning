# Position: Agent Failure Monitors Are Watching the Wrong Unit — Wasted Effort Belongs to the Agent, Not the Run

*Draft v3, 2026-12-23 (adds the live intervention, Section 4.6). Draft v2, 2026-12-17. Numbers are from `docs/positioning.md` and `docs/REPORT.md`; every number
has a script and a results file listed there.*

## Abstract

LLM coding agents waste a lot of effort: repeated commands, re-reading files they have just read,
malformed tool calls, hung terminals. A growing literature treats this waste as a warning signal
about the run in hand, to be monitored, used to predict failure, or used to stop the run early.
**This position paper argues that the community is watching the wrong unit. Wasted effort is a
property of the agent (its model, scaffold, effort setting and serving provider), not of the run.**

We support this with 8 public trajectory datasets: 71 agent configurations, three task families,
and about 125,000 runs, most with repeated attempts per task. We find:
- The agent explains 0.23–0.67 of the variance in run waste, and the task 0.01–0.06 on SWE-style
  data. With stricter detectors (held-out precision 0.91) the agent leads on every dataset,
  Terminal-Bench included: agent 0.18–0.75, task 0.01–0.06. Pass/fail is the mirror image: task
  0.24–0.62, agent 0.00–0.13.
- Task difficulty barely moves waste.
- Changing the agent moves its waste, while independent reruns of the same agent do not.
- What remains per run does not predict failure: pooled over seven datasets with agent and task
  held fixed, AUROC is 0.505 [0.494, 0.514].
- Acting on the run does not help either. In a pre-registered live experiment (990 runs), notices
  triggered by our detectors did not cut tokens (ratio 1.03 [0.94, 1.13]) and raised flagged waste
  by 4.2 steps per run.

A landscape analysis of 31 papers that evaluate run-level failure signals finds that 21 evaluate
pooled across tasks and agents. Pooled evaluation mostly measures which agent produced the run.
None of the 31 reports waste per agent.

We recommend reporting waste per agent next to resolve rate, evaluating monitors within (agent,
task), and spending engineering effort on the agent rather than on run-level waste alarms.

> **In a nutshell.** We do not argue that wasted effort is harmless, nor that run monitoring is
> useless. Waste costs 5–11% of tokens on open leaderboards, and monitors can catch
> infrastructure failures. Our claim is narrower. As a *signal*, waste tells you which agent you
> are running, not whether this run will fail. So the fix for waste is a better agent, and the
> evaluation of a monitor must hold the agent and the task fixed.

> **How is this new?**
> - Pooled studies (e.g. 2611.07238, 2602.11619) find waste and behaviour signals predict failure.
> - Controlled studies (2610.05572, 2610.35971) find they do not, once task and model are fixed.
> - 2611.08285 shows on SWE-bench Verified that failure predictors largely reproduce issue
>   difficulty and model ability.
>
> We reconcile these with one variance decomposition on repeated-attempt data, so the run-level
> part can be measured directly. We show that *waste specifically* is an agent trait that barely
> follows difficulty, test it with an agent-change quasi-experiment and placebo reruns, and map
> where run-level signal does exist: only with same-task references and the full run. We also
> measure how the field evaluates such signals.

## 1. Introduction

Agent leaderboards now publish full trajectories at scale: SWE-rebench, the Terminal-Bench 2.0
leaderboard, and the Nebius OpenHands corpus. A typical failed run on them is not a short miss. It
is a long sequence of loops, retries and re-reads. It is natural to read that waste as a symptom of
a run going wrong and to build monitors that watch for it. Several 2026 papers do exactly this, and
they disagree. Pooled across agents and tasks, waste predicts failure. Within a task and a model,
it does not.

We argue that both results are right, and that together they point to a different target. Waste
is set by the agent. The task barely moves it, its level barely follows difficulty, and the
run-level remainder is noise with respect to the outcome. Pass/fail is the opposite: it is set by
the task. A pooled monitor therefore learns to recognise weak agents, a thing the operator already
knows, and fails at the thing it is sold for, flagging the bad run of a given agent on a given
task.

**Contributions.**
1. A variance decomposition of run waste and of pass/fail into agent, task, agent × task and run,
   on 8 datasets, 7 of them with repeated attempts (Section 4.1).
2. Three tests that the agent, not the run, sets waste: a difficulty check, an agent-change
   quasi-experiment with placebo reruns, and a run-level null for failure prediction (Sections
   4.2–4.4).
3. A boundary on run-level signal. It exists only when a run is compared with solved runs of the
   same task, and only after the run has ended (Section 4.5).
4. A landscape analysis of 31 papers showing how the field evaluates run-level signals
   (Section 5).
5. A pre-registered live test of detector-triggered interventions, which do not cut cost
   (Section 4.6).
6. Recommendations R1–R5 to named actors (Section 7).

## 2. Related work: what "waste" means, and whether it signals failure

**Definitions.** "Waste" means three different things in this literature:
- removable tokens (the money view);
- unneeded actions (the behaviour view);
- stale context (the memory view).

| Work | Definition | Unit | Detection |
|---|---|---|---|
| Waste Your Money (2611.07238) | Content removable without changing the outcome: restated text, duplicate fetches, padding | Output-token spans, mostly reasoning | LLM judge, checked by deletion and re-execution |
| Cost-inefficient behaviours (2609.30725) | Re-reads covered by an earlier read; near-duplicate scripts; test re-runs with no patch change | Actions, with the run split at each patch change | Rules |
| TACT (2605.05980) | "Overacting": re-reading files, repeating searches | Actions | Model activations |
| Overthinking (2502.08235) | Too much reasoning relative to action | Whole run | Score per run |
| Wink (2602.17037) | Misbehaviours: loops, tool-call failures | Run events | Classifier on production traffic |
| AgentDiet (2509.23586), TraceLite (2610.28612) | Useless, redundant or expired context | Context tokens | Trimming; no waste labels |
| **This paper** | A step that yields no usable information or progress: not executed, re-fetches unchanged information, or repeats a failure unchanged | Actions | Six causal rules (current and earlier steps only), audited by two blind label passes |

Our definition is closest to 2609.30725: both are action-level and rule-based. What differs:
- **Causal and online:** each rule uses only the current and earlier steps, so it could run live.
- **No model in the measurement:** cheap enough for about 125,000 runs, and reproducible.
- **Broader coverage:** it includes malformed or rejected tool calls and hung commands.
- **Audited per detector** for precision and recall.
- **Converted to tokens and dollars.**

It does not cover waste inside reasoning text, which is the main target of 2611.07238. Our
contribution is not a new definition. It is a measurement design: causal action-level waste
applied to 71 agent configurations with repeated attempts. That design is what lets agent, task
and run be separated.

**Does waste signal failure? Two camps.**

*For: it predicts failure.* Every study in this camp evaluates pooled across agents or tasks.
- 2611.07238: failed runs have higher waste ratios, pooled.
- 2502.08235 and 2605.05980 (TACT): more overthinking and overacting go with lower resolve rates,
  across models.
- 2605.06455 (PrefixGuard) and 2608.03222 (FailFast-RestartSmart): learned monitors reach pooled
  AUROC up to 0.94.
- 2602.11619, 2610.22031 and 2612.09388: signal survives a difficulty control, but at task level
  or by difficulty band.

*Against: once agent and task are held fixed, there is no signal.*
- 2610.05572: behaviour features, including errors and repetition, give 0.50–0.55 within task.
  A difficulty oracle gets 0.945 pooled.
- 2610.35971: within-task AUC 0.50; the gain from restarts comes from choosing tasks.
- 2611.08285: predictors largely reproduce issue difficulty and model ranking.
- 2604.02547: the length–failure link flips once difficulty is controlled.
- 2610.18614: mostly null within task.

*Positive, but only with references from the same task.* 2602.19008 and 2610.19614 predict failure
for the same agent on the same task. They compare the run with successful runs of that same task,
which a monitor on a new task does not have (Section 4.5).

**Reading.** The two camps do not contradict each other. They measure different units: pooled
studies detect weak agents and hard tasks, while controlled studies ask about the run. Our variance
decomposition makes that difference explicit.

## 3. Setup

**Data.** All data are public leaderboard or corpus trajectories:

| Dataset | Configs | Tasks | Attempts |
|---|---|---|---|
| SWE-bench Verified (mini-SWE-agent) | 36 | 476 | 1 |
| SWE-rebench | 28 | 110 | 5 |
| SWE-rebench multilingual | 13 | 111 | 5 |
| Vendor CLIs (Claude Code, Codex, Cursor, Junie), Python | 8 | 110 | 2–5 |
| Vendor CLIs, multilingual | 3 | 111 | 5 |
| Terminal-Bench 2.0, Terminus-2 | 8 | 89 | 5 |
| Terminal-Bench 2.0, 11 other harnesses | 11 | 89 | 5 |
| Nebius OpenHands corpus | 1 | 6,306 | about 10.6 |

A *config* (agent) is a model with a scaffold, effort setting and serving provider.

**Waste.** Six causal, rule-based detectors flag a step using only the current and earlier steps:
- format errors;
- exact repeats;
- repeated errors;
- redundant views;
- timeouts;
- output overflow.

Run waste rate = flagged steps / steps. Two blind label passes cover 413 steps: a windowed pass,
and a full-run pass at higher reasoning effort, which agree at κ = 0.79. Under both, format errors
and exact repeats have precision ≥0.94. Timeouts and redundant views are less reliable, and
output-overflow flags are not waste. Recall is about 0.3 (0.25–0.36 by pass), so prevalence is a
lower bound. The main results also hold under two stricter definitions; Sections 4.2 and 4.3 say
where details change:
- **Format errors and exact repeats only:** the agent explains 0.16–0.77 of waste variance and the
  task 0.00–0.07, Terminal-Bench included.
- **A revised v2 rule set:** checked on a fresh held-out sample of 314 steps, its precision is
  0.87–0.91 against 0.79 for v1, with the same recall of about 0.3. It gives agent 0.18–0.75 and
  task 0.01–0.06, with within-(agent, task) AUROC 0.47–0.52.

**Variance components.** Random-effects ANOVA on balanced config × task × attempt cubes. Waste is
rank-transformed, and intervals come from 500 half-samples. Pass/fail is also fitted on the logit
scale with a crossed-effects logistic GLMM.

## 4. Evidence

### 4.1 Waste is the mirror image of pass/fail

| Dataset | Waste v1: agent | v1: task | Waste v2: agent | v2: task | Pass/fail: agent | Pass/fail: task |
|---|---|---|---|---|---|---|
| SWE-bench Verified | 0.36 [0.24, 0.47] | 0.06 | 0.30 [0.20, 0.41] | 0.05 | 0.06 | 0.51 |
| SWE-rebench | 0.47 [0.31, 0.63] | 0.04 | 0.50 [0.35, 0.66] | 0.04 | 0.06 | 0.47 |
| SWE-rebench multilingual | 0.65 [0.38, 0.93] | 0.03 | 0.75 [0.53, 0.96] | 0.02 | 0.10 | 0.37 |
| Vendor CLIs | 0.23 [0.00, 0.47] | 0.06 | 0.18 [0.02, 0.35] | 0.06 | 0.00 | 0.62 |
| Vendor CLIs multilingual | 0.67 [0.10, 1.00] | 0.01 | 0.56 [0.01, 1.00] | 0.01 | 0.01 | 0.52 |
| TB2 Terminus-2 | 0.16 [0.00, 0.36] | 0.19 | 0.40 [0.11, 0.68] | 0.05 | 0.07 | 0.46 |
| TB2 harnesses | 0.17 [0.01, 0.32] | 0.10 | 0.24 [0.02, 0.46] | 0.06 | 0.13 | 0.24 |

*Shares of rank-transformed waste (random-effects ANOVA on balanced config × task × attempt
cubes; 95% half-sample intervals). v1 is the pre-specified detector set; v2 is the revised set
evaluated on a held-out label sample (Section 3). Under v1, Terminal-Bench is the exception;
under v2 it is not.*

*Figure 1: `results/agent_level/fig_variance_components.png`.*

The pattern survives each robustness check:
- **Logit scale:** pass/fail task share 0.50–0.81, agent share 0.01–0.16.
- **Run length removed:** agent 0.43 vs task 0.05 on SWE-rebench.
- **Heavy-wasting outlier configs dropped:** agent 0.25 vs task 0.04.
- **Output-overflow flags dropped:** agent ahead of task on every dataset, including Terminal-Bench
  (0.23 vs 0.11).
- **Benchmark as a factor:** pooled over six datasets with benchmark as a task family, model
  explains 0.45 of waste variance, benchmark 0.002 and task within benchmark 0.03.

**Split-half reliability** of agent waste is 0.98–0.99 on SWE data.

### 4.2 Waste barely follows difficulty

- **SWE-rebench:** tasks that agents resolve 14% of the time and tasks they resolve 76% of the
  time get the same waste, 7.7% vs 7.6%.
- **SWE-bench Verified:** 8.7% vs 8.2%.
- **Agent ranks:** the ranking of agents by waste agrees across the hard and easy halves
  (ρ = 0.97–0.995).
- **Under the stricter definitions, hard tasks get a little more waste.** With v2 or with the two
  high-precision rules, the hard half wastes more on SWE-bench Verified (+0.7 points), TB2
  Terminus-2 (+1.1) and the OpenHands corpus (+0.5). Task ease and agent-adjusted waste
  correlate at ρ = −0.15 to −0.40 there, and not significantly on SWE-rebench, the CLIs or the
  TB2 harnesses. The gap is small next to agent differences: at most 0.3 standard deviations of
  agent mean waste on every dataset and definition, apart from v1 on TB2 (0.65, driven by
  timeouts). Agent ranks still agree across halves (ρ = 0.86–1.0).
- **Within one agent,** tasks do explain 0.25–0.45 of waste variance. But which tasks trigger
  waste differs by agent, so the shared task effect is small. Waste depends on how an agent meets
  a task, not on how hard the task is.

### 4.3 Changing the agent moves its waste; rerunning it does not

We compare 43 config pairs that ran on the same tasks and differ in one thing: effort, a
same-scaffold model upgrade, or a scaffold swap with the same model. Intervals come from a
task-paired bootstrap.

- **31 of the 43 pairs change waste significantly** (29 under v2, 32 with only the two
  high-precision rules).
  - Model upgrades can cut it by tens of points: DeepSeek V3.2 → V4 Pro, −42 points of waste and
    +40 of resolve. 8–9 of 10 upgrades are significant under every definition.
  - Scaffold swaps move it both ways: 18 of 26 under v1, 20 under v2 and under the high-precision
    rules.
  - Effort moves waste by less than one point, and whether it does so significantly depends on the
    definition. Along the Opus 4.8 ladder every step lowers the point estimate, but only 1 of the 6
    steps stays significant under v2. GPT-5.5 medium → xhigh adds 0.75 points under v1 and v2, and
    nothing with only the high-precision rules. Effort is the weakest of the three levers.
- **Placebo.** Two independent leaderboard runs of the same agent (MiMo-V2.5-Pro, same scaffold)
  differ by 0.1 points [−0.8, +0.5].
- **The serving provider is part of the agent.** The same model served through a different
  provider differs by 1.1 points.
- **Waste and capability are linked across agents:** ρ = −0.69 over 71 configs, negative within
  every dataset, and −0.72 over 35 models.

*Figure 2: `results/agent_level/fig_agent_changes.png`.*

### 4.4 The run-level remainder does not predict failure

Waste-rate AUROC for failure, at four levels of control:

| Dataset | Pooled | Same agent | Same task | Same agent and task |
|---|---|---|---|---|
| SWE-rebench | 0.59 | 0.52 | 0.65 | 0.52 |
| SWE-rebench multilingual | 0.64 | 0.53 | 0.73 | 0.53 |
| TB2 Terminus-2 | 0.60 | 0.58 | 0.59 | 0.53 |
| OpenHands corpus (1 agent) | 0.49 | = pooled | 0.50 | 0.50 |

- **The "same task, any agent" signal is agent identification.** On a fixed task, the failing run
  is usually the weaker agent's, and weaker agents waste more. Once agent and task are both held
  fixed, every dataset is at 0.48–0.53.
- **Pooled, the bound is tight.** Pooling all seven datasets with a task-cluster bootstrap, the
  within-(agent, task) AUROC is 0.505 [0.494, 0.514] with v1 and 0.515 [0.504, 0.526] with v2.
  The v2 interval just excludes 0.5, and that excess is run length: with length partialled out,
  v2 gives 0.510 [0.498, 0.520]. Of 62 agents with at least 20 mixed groups, 5 (v1) and 4 (v2)
  differ from 0.5 at p < 0.05, about the 3 expected by chance, and in both directions. Run length
  itself gives 0.54 pooled, but its direction flips by benchmark (0.45 on SWE-rebench, where longer
  runs succeed more; 0.56 on Terminal-Bench and OpenHands).
- **Prefixes carry nothing either:** on the OpenHands corpus, waste in the first 5–30 actions gives
  0.49–0.51.
- **Waste-based stop rules gain only between tasks.** A stop rule's advantage over a step cap
  survives shuffling its stop points among a group's attempts, so it is a between-task gain. Its
  within-task part is about one point and never significant.
- **Skipping predicted failures saves more.** Skipping predicted-to-fail (agent, task) pairs
  before running saves 10–36% of compute at 1% loss, more than any stop rule (2–11%).

### 4.4b Learned monitors do no better

A reviewer may object that waste rules are too simple. We therefore train failure monitors on
about 60 trajectory features per run prefix: action-kind shares, error rates and streaks, recent
errors, output and thought sizes, context growth, waste-flag shares, command diversity, edit–test
cycles and hashed command heads. All runs are scored out of fold, with 5-fold cross-validation
grouped by task. The design was fixed before any result (docs/decisions.md). Four monitors:
- **M1:** gradient boosting.
- **M2:** M1 plus the agent's identity.
- **M3:** a pairwise model trained only on (failed, solved) pairs inside (agent, task) groups, so
  trained for exactly the within-group task.
- **M4:** gradient boosting on features centred on the other parallel attempts of the same agent
  on the same task, a label-free reference.

| Prefix | M1 | M2 | M3 | M4 |
|---|---|---|---|---|
| 10 steps | 0.496 [0.486, 0.505] | 0.498 [0.488, 0.507] | 0.496 [0.487, 0.506] | 0.495 [0.486, 0.505] |
| 20 steps | 0.496 [0.487, 0.506] | 0.496 [0.486, 0.506] | 0.503 [0.493, 0.513] | 0.500 [0.490, 0.510] |
| Full run | 0.567 [0.555, 0.580] | 0.567 [0.553, 0.579] | 0.572 [0.561, 0.584] | 0.548 [0.538, 0.558] |
| Full run, normally finished runs only | 0.517 [0.505, 0.530] | | 0.529 [0.518, 0.540] | |

*Within-(agent, task) AUROC for failure, pooled over 7 datasets; 95% (dataset, task) cluster
bootstrap. Prefix rows use runs still running at that step.*

- **Pooled, the same monitors score 0.52–0.65 at 20 steps** (Terminal-Bench 0.63–0.65). Within
  (agent, task) every monitor is at chance.
- **The full-run excess is how the run ended.** Dropping features about the run's end changes
  nothing (0.567). Keeping only runs that finished normally removes most of it (0.517; Terminal-
  Bench 0.67 → 0.54, OpenHands 0.58 → 0.53). The harness already reports timeouts and crashes.
- **The monitors would have found a real signal.** In a positive control, we plant a within-group
  signal in one real feature. M1 recovers a planted 0.536 as 0.520 and a planted 0.577 as 0.568,
  well outside the null band of ±0.01.
- **Order-aware monitors do no better.** Aggregate features discard order, so we also train
  monitors on the ordered per-step sequence of the first k steps (16 inputs per step: action kind,
  exit status, waste flag, output and thought size, context growth, repeated and first-use
  commands) with gradient boosting (S1) and a two-layer perceptron (S2), and on step bigrams and
  trigrams with gradient boosting (S3) and a within-pair pairwise model (S4). Design fixed in
  advance. Within (agent, task) at 20 steps: S1 0.504 [0.495, 0.513], S2 0.502 [0.492, 0.511],
  S3 0.491 [0.481, 0.500], S4 0.503 [0.493, 0.512]; at 10 steps 0.497–0.507. Pooled, the same
  models reach 0.52–0.63. (Sequence models are sklearn; no recurrent or transformer model was run.)

- **An LLM judge does no better within pairs.** Claude subagents read the issue and the first 20
  steps of SWE-rebench runs (no agent name or outcome) and give P(fail). On 150 (agent, task)
  pairs, one failed and one solved run judged by different judges, the failed run gets the higher
  P in 0.523 [0.453, 0.593] of pairs. On 150 uniformly drawn runs the same judge scores 0.617
  [0.524, 0.708] pooled. M1 at 20 steps on the same runs: 0.513 within pairs, 0.568 pooled; the
  waste rate: 0.490 and 0.497. The judge sees difficulty and agent style, as the feature monitors
  do, and not which attempt fails. This is a 450-run sample; the within-pair interval rules out
  more than about 0.59.
- **A published trained monitor does not transfer to these runs.** We scored the released StopLoss
  monitor (2610.25525; Qwen2.5-7B with its LoRA, seed 0) on 62,412 windows of our 15,388 SWE-rebench
  runs at checks k = 5-50, with its own window code. Pooled AUROC is 0.52-0.54 with every interval
  including 0.5. By our pre-registered rule this is a failure to transfer (StopLoss was trained on
  Terminus-2 runs), so its within-(agent, task) values (0.50-0.51) say nothing about our claim.
  Without the 35 repositories in its training data, pooled AUROC is 0.57-0.59 and within (agent,
  task) 0.51-0.53. Our scoring is not the cause: on a sample of StopLoss's own training windows the
  same pipeline gives AUROC 0.87. Trained monitors can be specific to the scaffold they were
  trained on.
- **The same holds on Terminal-Bench, where pooled scores are highest.** A pre-specified
  replication on Terminal-Bench 2 (Terminus-2 and 11 other harnesses, first 10 steps, 120 pairs,
  360 runs, canonical task wording so no scaffold preamble identifies the agent): the judge scores
  0.816 [0.740, 0.884] pooled and 0.517 [0.433, 0.604] within pairs. M1 at 10 steps: 0.810 pooled,
  0.500 within pairs. The pooled number is large because the uniform sample mixes harnesses with
  failure rates of 27% and 73%; recognising the harness is enough.

### 4.5 Where run-level signal does exist

The landscape (Section 5) finds two positive within-(agent, task) results, and both compare the
run with other runs of the same task. We reproduce that. A run's mean action-signature similarity
to its group's solved vs failed runs is scored leave-one-out against a 200-draw permutation null.
Leave-one-out scores have a null below 0.5.

- **The full run beats the null on 6 of 7 datasets** (AUROC excess +0.06 to +0.16).
- **After 10 or 20 steps the excess is ≤0.04** on 6 of 7.
- **References from other tasks carry nothing.** The one exception, Terminal-Bench, comes from
  runs that hit the harness wall-clock limit.
- **Part of the full-run signal is how the run ended.** Dropping abnormal endings weakens it.

So run-level signal requires solved runs of the same task and the finished trajectory. A monitor
on a new task, mid-run, has neither.

### 4.6 Acting on run-level waste does not cut cost: a live experiment

If waste is noise at the run level, reacting to it inside a run should not pay off. We tested this
directly, with a design fixed before any run (`docs/methods_plan.md`).

- **Setup.** mini-SWE-agent 2.4.6 (stock SWE-bench configuration, step limit 250) with gpt-oss-20b
  (llama.cpp), on the SWE-rebench Python tasks whose gold patch passes in our sandbox (99 of 110).
  Two arms, 5 attempts each, paired by (task, attempt) with the same seed: 990 runs.
- **Intervention.** When a detector fires, the model sees a shorter or annotated observation
  (commands still run): an exact repeat becomes a one-line pointer to the earlier step; a
  re-read shows only lines not seen since the file last changed; a repeated error gets a one-line
  "same error as step k" note.
- **Cost, primary:** token ratio 1.027 [0.938, 1.125]; no saving.
- **Safety, primary:** resolve 11.1% vs 11.9%, difference −0.8 points [−4.0, +2.2]; the lower
  bound sits on the pre-registered −4-point margin, so non-inferiority is not shown.
- **Behaviour:** flagged waste rose by 4.18 steps per run [3.36, 5.10]. After a notice the same
  waste followed within three steps more often than in control: 0.24 vs 0.14 for exact repeats,
  0.67 vs 0.32 for re-reads. Only the repeated-error note lowered recurrence (0.11 vs 0.16).
  Shortened observations appear to send the model back for the full output.
- **Heterogeneity (exploratory):** tasks in the top third of control waste used fewer tokens
  (0.87 [0.76, 1.01]); the bottom third used more (1.32 [1.13, 1.57]).
- **Robustness.** llama.cpp sometimes rejects gpt-oss replies as unparseable. Part-way through,
  the handling changed from retrying the attempt to counting it as an in-run format error, as
  logged in advance. Rerunning all 26 affected tasks under the new rule (260 runs) gives token
  ratios of 1.03 [0.94, 1.13] and 1.05 [0.96, 1.15], and waste increases of +4.1 and +4.4, in the
  two pre-specified replacement datasets. Non-inferiority holds in both (lower bounds −3.6 and
  −2.6) but not in the primary, so by our pre-specified rule it is not claimed.

The intervention is a scaffold change, and like the scaffold swaps in Section 4.3 it moved waste
substantially, here upward. So waste does respond to changing the agent. But a cheap, detector-
triggered fix applied run by run did not make the agent cheaper, and made it loop more. This is
one model with a low resolve rate; Section 8 lists it as a limitation.

## 5. How the field evaluates run-level failure signals

Following the landscape method of recent position papers:
- **Pool:** 26 fixed arXiv queries plus a related-work pool, 849 papers.
- **Prefilter:** a stated rule, keeping 203. A recall check against 7 known papers led to one fix.
- **Screen:** manual, keeping 31 papers that evaluate a run-level failure signal for LLM agents.
- **Coding:** each paper's unit of evaluation, use of repeated attempts, and agent-level
  reporting. Protocol and coding sheet: `docs/landscape_protocol.md`,
  `results/landscape/coding.csv`.

| Unit of the main evaluation | Papers |
|---|---|
| Pooled across tasks (and agents) | 21 |
| Pooled, held-out tasks | 1 |
| Difficulty-stratified, or a task-level signal | 3 |
| Within task, any agent | 1 |
| Within agent and task | 5 |

- 11 of 31 have repeated attempts in their data; only 5 use them for a within-(agent, task) test.
- Of those 5, the three with task-agnostic signals report nulls. The two positives use same-task
  references.
- **None of the 31 reports how its signal's level varies by agent.**

## 6. Alternative views

**AV1: "Waste varies more across tasks than across models" (2611.07238).**
*Response.* We agree that within one agent, tasks matter (0.25–0.45 of variance). But the shared
task effect is small, and with benchmark modelled as a factor over 71 configs, model dominates
(0.45 vs 0.03). The disagreement is about the unit of analysis, which our decomposition makes
explicit.

**AV2: "On Terminal-Bench waste does depend on the task."**
*Response.* Partly conceded. Stuck terminals are task-triggered, and waste rises on hard tasks
there (11.5% vs 8.6% under v1; 3.6% vs 2.5% under v2). Most of the v1 task dependence, however,
comes from flags the audit rejected: output overflows (0 of 35 audited flags were waste) and
first timeouts. Without them the agent leads: 0.23 vs 0.11 without overflows, 0.40 vs 0.05
under v2, 0.45 vs 0.03 with only the two high-precision rules. We scope the claim to the agents
and benchmarks studied.

**AV3: "A better detector would find run-level signal."**
*Response.* Possible: by our audits the detectors catch only about a third of wasted steps. But:
- learned monitors on about 60 features, including one trained only on within-group pairs, are at
  0.495–0.503 at 10 and 20 steps (Section 4.4b), and a planted signal of 0.536 is recovered;
- the v2 detectors raise held-out precision from 0.79 to 0.91 and leave the within-(agent, task)
  AUROC where it was (pooled 0.515 [0.504, 0.526]);
- low recall alone cannot hide much: if missed wasted steps are missed at random, simulated
  thinning at recall 0.2–0.45 keeps a within-group correlation of 0.75–0.82 with the true waste
  rate, so a perfect-recall detector would reach at most 0.53–0.54. The misses look like the hits:
  the 20 wasted steps the detectors missed in the held-out sample are overlapping re-reads and
  searches (8), reruns on an unchanged state (5), non-actions (4) and repeated failed edits (3),
  the same families caught with finer state tracking. Waste outside these families, such as a
  wrong overall approach, is not covered by this bound;
- a per-file redundancy rule, whose extra flags are 93% waste and which fixed half of the first
  audit's misses, moves no within-group AUROC by more than 0.01;
- learned monitors in the landscape also report nulls within (agent, task);
- the only positive signal requires same-task references.

The burden is on a proposed monitor to show signal within (agent, task).

**AV4: "Pooled AUROC is what a deployer sees."**
*Response.* A deployer runs one agent. Pooled AUROC rewards recognising the agent, which the
deployer already knows. The relevant number is the same-agent level, which is near chance.

**AV5: "This is just 2611.08285."**
*Response.* That work shows failure predictors reproduce difficulty and model ability, on
single-attempt data. We add:
- repeated attempts, so the run-level part is measured rather than inferred;
- waste specifically, with its difficulty invariance and agent-change evidence;
- the reference-signal boundary;
- the landscape measurement.

## 7. Recommendations

- **R1 (leaderboard operators).** Report waste rate and wasted tokens per agent next to resolve
  rate. It is reliable (split-half 0.98–0.99) and costs nothing to compute from published
  trajectories.
- **R2 (monitor and failure-predictor authors).** Report AUROC within (agent, task) on
  repeated-attempt data, calibrated against a permutation null, alongside any pooled number.
- **R3 (benchmark maintainers).** Publish at least 3–5 attempts per (agent, task), so that the
  run-level part can be separated from agent and task.
- **R4 (agent developers).** Treat waste as an agent defect to engineer out, through model,
  scaffold and provider choice; effort settings move it by under a point. It moves by up to tens
  of points across agents, and barely with the task. Test such changes live with repeated
  attempts: our detector-triggered notices, which looked like a 5% context saving offline,
  increased waste live (Section 4.6).
- **R5 (practitioners seeking compute savings).** Prefer pre-execution triage of (agent, task)
  pairs over run-level stop rules. On our data it saves 2–13× more compute at matched loss.

## 8. Limitations

- Detector labels were audited by a model (two passes, κ = 0.79), not a person.
- SWE-bench Verified has one attempt per agent.
- Terminal-Bench balanced subsets cover its easier tasks.
- Agent-change pairs share configs, so their correlations are descriptive.
- The effort evidence rests on two model families, and its significance depends on the detector
  definition.
- The live intervention (Section 4.6) uses one open model with a low resolve rate (12%) and one
  scaffold; it shows that one cheap fix fails, not that every run-level intervention does. The
  causal claim that agent changes move waste still rests mainly on observational agent changes.

## 9. Conclusion

Wasted effort in LLM coding agents is real and costly, but it is a property of the agent. Measured
at the run, it reflects which agent you ran, not whether this run will fail. The community's
monitoring effort should move to the unit where waste lives: report it per agent, evaluate
monitors with the agent and task held fixed, and fix the agent.
