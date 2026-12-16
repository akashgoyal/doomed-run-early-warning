# Positioning (2026-12-16)

## Why the old framing had to change

The old framing, "reconcile the two literatures", is not distinct enough. arXiv 2610.05572 already
makes the methodological point: pooled AUROC is dominated by cross-task pairs, and failure monitors
must be judged within task. Our control-level table restates their argument with more data.

The accepted ICML 2026 position papers (213 titles, `results/lit/icml2026_position_titles.txt`)
each state **one claim that no camp already owns**. They often use the form "X is a property of Y,
not Z", for example:
- "Explanation Stability Is a Property of the Model–Method Pair, Not the Model"
- "Model identity in machine learning is a convention, not a property"
- "Privacy Is a Claim, Not a Property of Synthetic Data"
- "Agentic Safety is an Epistemic Property, Not a Behavioral One"

## The new claim

**Title (recommended):** *Position: Wasted Effort Is a Property of the Agent, Not of the Run*

Alternatives:
- *Position: Success Belongs to the Task; Waste Belongs to the Agent*
- *Position: Report Agent Waste as an Agent Property, Not a Failure Signal*

**Thesis.** On common scaffolds, how much an agent wastes is set by the model–scaffold pair. It
barely depends on the task, and it carries no information about the run in hand. Pass/fail is the
mirror image: it is set mostly by the task. Two prescriptions follow:
1. Report waste per agent, next to resolve rate, as a task-mix-invariant efficiency measure.
2. Spend effort on fixing the agent (model, scaffold, effort setting), not on run-level monitors
   built from waste.

## How it differs from each existing camp

| Camp | Their claim | Our relation |
|---|---|---|
| Pooled monitors (2608.03222, 2605.06455, 2602.11619) | Waste/behaviour predicts failure (AUROC up to 0.94) | Their signal is mostly *which agent*: waste is an agent label, so pooled AUROC measures agent identity. |
| Controlled null (2610.05572, 2610.35971) | Monitors are at chance within task; allocate across tasks instead | We agree at run level and replicate on their corpus (0.500). They do not explain *why*; our answer is that waste lives at the agent level, and what lives there can still be used. |
| Waste cost (2611.07238) | About 18% of tokens wasted; waste varies more across tasks than models; no waste–success trade-off | **Direct disagreement, testable.** On the three common-scaffold SWE datasets, config explains 7–32× more waste variance than task (1.6× on vendor CLIs; less than task on Terminal-Bench), in their unit (wasted-token share) as well as ours. Their result pools 5 different benchmarks, where "task" includes the benchmark. |
| Waste cost (2609.30725) | Three inefficient behaviours cost 7–23% | Complementary; they note Claude Code is least wasteful, which is an agent-level fact. |

## Evidence we already have (`scripts/agent_level.py`, `results/agent_level/agent_level.json`)

Variance in the run-level waste rate explained by config versus task, against the same for pass/fail:

| Dataset | Waste: config | Waste: task | Pass/fail: config | Pass/fail: task |
|---|---|---|---|---|
| SWE-bench Verified (36 configs) | 0.29 | 0.04 | 0.06 | 0.53 |
| SWE-rebench (28) | 0.62 | 0.02 | 0.07 | 0.48 |
| SWE-rebench multilingual (13) | 0.80 | 0.03 | 0.10 | 0.39 |
| Vendor CLIs (8) | 0.18 | 0.11 | 0.00 | 0.64 |
| TB2 Terminus-2 (8) | 0.11 | 0.16 | 0.08 | 0.44 |
| TB2 harnesses (11) | 0.07 | 0.13 | 0.11 | 0.33 |

Further checks:
- **Difficulty invariance.** Split tasks into a hard and an easy half by mean resolve rate.
  - SWE-rebench: resolve rate is 14% vs 76%, but waste is 7.7% vs 7.6%.
  - SWE-bench Verified: 35% vs 92% resolved; 8.7% vs 8.3% waste.
  - Config waste ranks agree across halves (Spearman 0.97–0.995 on SWE data), more than resolve
    ranks do (0.84–0.92).
- **Reliability.** Split-half reliability of config waste is 0.98–0.99 on SWE data and 0.81–0.91
  elsewhere.
- **Same result in tokens.** In wasted-token share, the unit of 2611.07238, the decomposition is
  the same (SWE-rebench: config 0.62, task 0.02).
- **Run level.** Within a model and task, AUROC is 0.48–0.53 on all 8 datasets, including 0.500 on
  67k OpenHands runs.
- **Waste moves when the agent changes:**
  - effort ladder: Opus 4.8 drops from 7.7% to 1.2% waste from low to xhigh effort;
  - same model, different harness on TB2: Opus 4.6 wastes 2.9–10.6%.

**Scope limit (state it in the paper):** on Terminal-Bench and vendor CLIs, task and config ×
task interactions matter more. Stuck terminals and runaway loops depend on the task, and waste is
higher on hard TB2 tasks (11.5% vs 8.6%). The claim is strongest for fixed-scaffold, issue-fixing
agents.

**What did not hold up:** waste is *not* a general cheap substitute for resolve rate when ranking
agents from a few tasks. It beats resolve rate at 3–10 tasks on SWE-rebench and multilingual, but
loses on SWE-bench Verified and Terminal-Bench. We will not claim it.

## How the experiments change

- **Promote to the main results:**
  - the variance decomposition (new headline figure: waste vs pass/fail, config vs task);
  - difficulty invariance;
  - reliability;
  - the agent-change evidence (effort ladder, harness).
- **Add:**
  1. A formal test against 2611.07238: rerun the decomposition with benchmark as a factor (SWE
     plus TB2 together) to show their "task" effect is a benchmark effect.
  2. Mixed-effects variance components with bootstrap intervals in place of the R² shares.
  3. Within-model agent changes as a quasi-experiment. This means effort levels and harnesses for
     the same model, and model upgrades within one family.
- **Demote to supporting sections:**
  - the control-level table, early warning and stop rule (they now follow from the thesis);
  - wasted-token totals, peak context, divergence and diversity.
- **GPU intervention:** reframe it as changing the agent, a scaffold-level fix measured across
  tasks, rather than a run-level monitor. It stays optional.
