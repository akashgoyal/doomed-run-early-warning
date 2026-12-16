# Related work (full-text check, 2026-12-16)

Every paper below was read in full text (arXiv PDF), not just its abstract. The search ran 38 arXiv
queries, returned 492 unique papers, shortlisted 35 by title and abstract, and read those in full.
The queries and the shortlist are in `results/lit/`. Numbers quoted here are from the papers' own
text.

## Verdict on our novelty claims

| Our claim | Status after the full-text check |
|---|---|
| "First cost accounting of wasted agent actions" | **No longer true.** Two 2026 papers measure it (below). Ours is broader (about 45k runs, 88 configs, two benchmarks plus vendor CLIs) and uses validated, rule-based, online-computable detectors, but it is not first. |
| Waste does not predict failure within the same task and model | **Replication.** Two concurrent papers already show within-task AUROC ≈ 0.50 for early monitors, including behavioural count features with repetition and error counts. We extend this to frontier leaderboard configs, 5 languages and vendor CLIs, broken down by waste type. |
| Longer runs succeed more often within task | **Replication.** Also found by 2604.02547. |
| Waste is mostly a model trait (ρ = −0.84) | **Partly new, and in tension with 2611.07238**, which finds waste "varies more across tasks and agent settings than across models" and "no clear trade-off" with success across 6 models. Their measure differs: LLM-judged removable *tokens*, not wasted actions, across five benchmarks. |
| Effort level moves waste and success together (Opus 4.8, low → xhigh) | **New as stated.** Complements 2610.34491, which finds higher effort overspends on tasks lower effort already solves. |
| Waste as a stop rule beats a step cap at matched loss | **Dropped after the decomposition: the gain is between-task.** Original reasoning: 2610.35971 shows that a learned stopping rule's gain over random restarts comes almost entirely from *between-task* allocation. 2610.05572 shows abort-only stopping is dominated by task-level allocation unless within-task AUROC reaches about 0.84–0.93. Our stop-rule gain must be decomposed into between- and within-task parts before it can be claimed. |

## 1. Measuring waste and its cost (closest prior work)

- **Zeng et al., "How Do AI Agents Waste Your Money?", arXiv 2611.07238 (Nov 2026).**
  - **Method.** An LLM judge marks removable spans ("restated", "duplicate fetch", padding and
    others) in traces from 6 models on 5 benchmarks, including SWE-bench Verified. It is validated
    by deleting the spans and resuming execution: removing 41–46% of reasoning largely preserves
    success.
  - **Findings.**
    - About 18% of output tokens are waste.
    - Failed trajectories have higher waste ratios in visible responses and tool calls.
    - No clear waste–success trade-off across models.
    - Waste varies more across benchmarks than across models.
  - **How we differ.**
    - We measure wasted *actions* with cheap causal rules, not an LLM judge.
    - We cover far more configs on one fixed scaffold.
    - We test the within-model, within-task link to failure, which they don't.
- **Hu et al., "Analyzing and Mitigating Cost-Inefficient Behaviors in Coding Agents", arXiv
  2609.30725 (Sep 2026).**
  - **Data.** 1,200 trajectories on SWE-bench Verified: Claude Code with Sonnet 4.6, plus
    mini-SWE-agent with 3 models.
  - **Behaviours.** Three, which overlap with ours:
    - *subsumed retrieval*: a re-read covered by an earlier read, close to our redundant_view;
    - *similar script generation*: not covered by our detectors;
    - *test re-execution* without a patch change in between: close to our exact_repeat and
      repeated_error. They also split windows at patch updates.
  - **Findings.**
    - The three behaviours affect 79–98% of tasks and cost 6.86–22.75% of task cost.
    - Claude Code is consistently the least inefficient, which matches our finding that vendor CLIs
      waste less.
    - Developer-written skills cut cost by up to 41.73%. Agent-synthesised skills help less.
  - **Not covered.** No failure prediction and no within-task analysis.
- **AgentDiet, Xiao et al., arXiv 2509.23586.** Confirmed. Removes useless, redundant and expired
  content from the context at inference time: input tokens −39.9% to −59.7%, cost −21.1% to −35.9%,
  same performance. It trims context; it does not measure wasted actions.
- **TraceLite, arXiv 2610.28612.** Training-free trace compression with mini-SWE-agent on SWE-bench
  Verified: input tokens −33%, API cost −21%. It documents cross-step overlap in observations
  (re-reads).
- **"How Do AI Agents Spend Your Money?", arXiv 2604.22750.** Confirmed. Token consumption across
  up to 12 models, 2 harnesses and repeated runs:
  - Cost is input-dominated.
  - The most expensive run of a task typically uses 2× the tokens of the cheapest.
  - Human-labelled difficulty predicts cost poorly.
- **"Token Reduction Is Not Cost Reduction", arXiv 2607.12161.** With Claude Code, compressing tool
  output by 38% raised billed cost by 6.8% because of prompt-cache effects. Relevant to our
  character-based cost proxy (see Threats in REPORT).
- **Wink, arXiv 2602.17037.** Production traffic: misbehaviours (loops 5.2%, tool-call failures
  14%) in about 29% of trajectories, with asynchronous course-correction. Includes a re-read
  intervention ("reuse existing file content").
- **Overthinking, arXiv 2502.08235; TACT, arXiv 2605.05980.**
  - 2502.08235 uses reasoning-vs-action scores on SWE-bench and correlates them with lower
    resolution *across* models.
  - TACT's "overacting" (re-reading files, repeating searches) is close to our redundant reads. It
    is detected in activations and correlates with lower resolve rate.
- **Infinite loops, arXiv 2607.01641.** Confirmed. Static analysis of agent *application code*
  for unbounded loops (IAL-Scan). It is not about trajectories.

## 2. Failure prediction and the within-task problem

- **EsfandyariDoulabi et al., arXiv 2610.05572 (Oct 2026).**
  - **Data.** Repeated-attempt corpora: SWE-agent with 3 LLMs, the Nebius SWE-rebench OpenHands
    corpus with 1 LLM and 6,306 instances (not the leaderboard data we use), LiveClawBench and a
    hidden-state corpus.
  - **Findings.**
    - More than 99.93% of pooled-AUROC pairs are cross-unit.
    - A difficulty oracle reaches pooled AUROC 0.945 and 0.500 within task.
    - Behavioural features (turn counts, lengths, *error tokens, repetition*, tool diversity),
      released monitors and hidden-state probes all sit near 0.50–0.55 within task.
    - Under fixed budgets, task-level allocation beats abort-only stopping. Run-level monitoring
      pays only at within-task AUROC ≈ 0.84–0.93.
- **Srinivasan et al., "Continue or Restart?", arXiv 2610.35971 (Oct 2026).**
  - **Data.** 147,002 traces in 4 model-framework settings (the Nebius SWE-rebench OpenHands corpus
    and NVIDIA Open-SWE-Traces).
  - **Findings.**
    - Within-task AUC is 0.50 [0.48, 0.51] at 20k tokens. Count features plus a task-rate oracle
      give within-task AUC 0.50 at 5k tokens and 0.53 at 60k.
    - The gain of learned restarts over random restarts (up to 1.98 points) comes from between-task
      allocation. The within-task part is −0.11 to +0.24 points.
    - Uninterrupted continuation beats both restart policies in 216 of 224 configurations.
    - Abort-only stopping is "a delayed task filter", dominated by pre-execution filtering.
- **Behavioural Drivers, arXiv 2604.02547.** 9,374 trajectories from 19 agents on 500 tasks. The
  length–failure correlation "reverses direction once task difficulty is controlled". This matches
  our finding.
- **Cross-framework behaviour, arXiv 2605.18332.** 64,380 SWE-bench runs from 126 configs.
  Behaviour–outcome effects often flip sign across configurations; for error rate, 47 configs go
  one way and 48 the other. This supports reporting per-config and same-config results, as we do.
- **Monitors reporting pooled or near-pooled AUROC:**
  - FailFast-RestartSmart (arXiv 2608.03222): saves 14.6–20.4% of tokens at 5% FPR; pooled.
  - StopLoss (arXiv 2610.25525): trained on SWE-rebench GPT trajectories; cost-tier AUC about 0.6;
    lowers cost per solve by 4.5% on Verified.
  - Doomed from the Start (arXiv 2607.06503): hidden-state probes; non-coding tasks.
  - AgentStop (arXiv 2605.15206): energy.
  - PrefixGuard (arXiv 2605.06455) and Automata from Agent Traces (arXiv 2608.23670): pooled
    AUROC up to 0.94.

  None of these reports within-task AUROC on repeated attempts.
- **Behavioural consistency, arXiv 2602.11619.** Variance across runs as an uncertainty signal,
  AUROC 0.62–0.78. Mostly HotpotQA, with a small SWE-bench check.

## 3. Repeated runs, harnesses and effort

- **Randomness in agentic evals, arXiv 2602.07150.** 60k SWE-bench Verified trajectories.
  Single-run pass@1 varies by 2.2–6.0 points, and trajectories diverge within the first few percent
  of tokens.
- **Harness effects:**
  - arXiv 2610.04433 runs 7 models through Claude Code, mini-SWE-agent and OpenCode. A harness swap
    changes about as many outcomes as a rerun.
  - arXiv 2609.32459 finds harness value depends on model and task.

  Together they caution that waste levels are partly harness-specific, which is our CLI vs
  common-scaffold contrast.
- **Effort economics, arXiv 2610.34491.** Higher effort loses tasks that lower effort solved and
  costs up to 42× more on easy tasks.
- **Short Branching, arXiv 2612.08921.** 444 rollouts on 111 SWE-rebench issues. 54.6% of resolved
  rollouts had shorter resolving paths. Repeated inspection is a cause of delay.

## What remains ours

1. **Scale and coverage.** A wasted-action census on a fixed scaffold across 36 SWE-bench models,
   28 + 13 SWE-rebench configs (Python and multilingual), and 11 vendor CLI configs, with dollar
   cost.
2. **Validation.** Cheap, causal, online-computable detectors with a blind label audit of 413
   steps, per-type precision and recall estimates.
3. **A within-task null broken down by waste type.** It holds on frontier leaderboard models and
   vendor CLIs, with format errors as the only partial exception.
4. **Two within-model results.** The effort ladder (Opus 4.8: low → xhigh cuts waste 7.7% → 1.2%
   and raises resolution 53.6% → 63.2%). A config-level link between capability and waste
   (ρ = −0.84), which contrasts with 2611.07238.
5. ~~The stop rule.~~ Decomposed on 2026-12-16 (`results/stop_decomposition.json`). The gain is
   between-task, and pre-execution task skipping beats it, so it is dropped as a contribution.

## Addendum: recent agent-trajectory papers (abstract-level check, 2026-12-16)

These 14 papers came from a list the user supplied. Each was checked on arXiv by title, and the
id and abstract are saved in `results/lit/trajectory_papers.json`. A venue is given only where the
arXiv comment states it. Venues from the user's list that arXiv doesn't confirm are marked
"(unconfirmed)".

| Paper | arXiv | Venue | What it does | How it relates to this study |
|---|---|---|---|---|
| Who&When: Which Agent Causes Task Failures and When? | 2505.00212 | ICML 2025 (unconfirmed; arXiv: camera-ready) | Failure-attribution benchmark for multi-agent systems; best method 53.5% agent-level, 14.2% step-level accuracy | Our detectors are a cheap step-level attribution signal. Within a task they do not pick the failing attempt, and the failed-vs-solved waste gap is near zero early in the run and grows late (see REPORT, "Links to recent work"): waste behaves like a symptom, not the decisive step. |
| Tree-GRPO: Tree Search for LLM Agent RL | 2509.21240 | ICLR 2026 | Tree rollouts sharing prefixes give step-level preference signals from outcome rewards | Our 5-attempt groups are independent rollouts, not trees: 63–78% of failed/solved pairs differ at the first command, so prefix-based credit has little to share. Waste would be a poor step reward: it does not separate a model's failed from solved attempts. |
| iStar: Agentic RL with Implicit Step Rewards | 2509.19199 | ICLR 2026 (unconfirmed) | Implicit PRM learned alongside the policy gives step rewards | Same caution as Tree-GRPO for a rule-based "waste penalty": within-task it is not aligned with the outcome. |
| SPA-RL: Stepwise Progress Attribution | 2505.20732 | not stated | Splits the final reward into per-step progress | Our flagged steps are "no progress" by construction, yet their rate barely differs between failed and solved attempts; progress attribution needs more than repetition signals. |
| SENTINEL: Weakness-Targeted Task Evolution | 2606.12908 | not stated | Tracks outcomes per training task and generates tasks at the policy's weak spots | Matches our stop-rule decomposition: the useful signal is between tasks (which tasks a model fails), not within a run. |
| DR Tulu (RLER: RL with Evolving Rubrics) | 2511.19399 | ICML 2026 | Rubric rewards that co-evolve with the policy for deep research | Background only (rewards for long-form research, not coding agents). |
| RAGEN-2: Reasoning Collapse in Agentic RL | 2604.06268 | ICML 2026 (unconfirmed) | Entropy (within-input diversity) misses template collapse; cross-input mutual information tracks performance | We test both on frozen models: within-task attempt similarity does not predict pass@5. The cross-task proxy (same-task minus different-task similarity) is related to config resolve rate in 2 of 6 datasets: a weak replication outside RL training. |
| AgentProcessBench | 2603.14465 | not stated | 1,000 trajectories, 8,509 human step labels for tool agents; LLM judges lean positive | Closest resource. Ours is larger but rule-labelled (about 53k runs and 2.8M labelled steps), with a Claude-labelled audit; a human audit is pending. |
| Agent World Model | 2602.10090 | ICML 2026 | 1,000 synthetic code-driven environments for agent RL | Background (environments). |
| Scaling Agent Learning via Experience Synthesis (DreamGym) | 2511.03773 | ICLR 2026 (unconfirmed) | Reasoning-based experience model synthesises rollouts for RL | Background (experience data). |
| Trace2Skill | 2603.25158 | not stated | Distils lessons from many trajectories into reusable skills | Possible third arm for the GPU intervention: a hint mined from common waste patterns. |
| ACON: Optimizing Context Compression for Long-horizon Agents | 2510.00615 | ICML 2026 | Learned compression guidelines for observations and history; 26–54% peak-token reduction | Our peak-context ceiling puts waste-only compression on the same footing: masking wasted outputs cuts peak context by 1–12% on average (dropping wasted steps entirely: 2–16%). Rule-based waste masking is a cheap but much smaller lever. |
| When Can Agents Forget Their Reasoning? (ICLR compression) | 2609.29875 | not stated | Training-free removal of old reasoning blocks; −25.5% input tokens, slightly higher reward | Complementary: they drop reasoning and keep observations; waste masking drops repeated observations and keeps reasoning. Their "trajectory amplification" is why our intervention needs a live run, not offline replay. |
| Imagine-then-Plan | 2601.08955 | EMNLP 2026 | World-model lookahead for agent planning | Background only. |
