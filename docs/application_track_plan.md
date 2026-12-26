# Application-driven track: plan (fixed 2026-12-24)

Changes after this date go to docs/decisions.md. This plan changes the paper's framing and adds
analyses. It does not change any design, analysis or result already fixed or obtained:
docs/methods_plan.md (Experiment 1), docs/n3_stoploss_plan.md (N3) and docs/novelty_plan.md (E1b,
E3, E4) stay in force as written.

**Nothing is dropped.** The position draft `docs/paper/draft.md` (v3) stays in the repo unchanged,
as the record of the position version. The application version is written as a new file,
`docs/paper/draft_app.md`. Section 6 of this plan lists every result obtained so far and the place
it takes in the new paper; the ones without a main-text slot go to an appendix, none is deleted.

## 1. Why this track

The track is for papers whose "primary contribution arises from addressing the needs of a
meaningful real world application or use case", where the application "substantially informs the
problem formulation, methodology, data, constraints, evaluation, or other scientific choices". It
does not require a new algorithm.

Our work is an empirical study (about 125,000 public runs, a 990-run pre-registered live
experiment, a 120b replication, and planned branching and assigned-agent experiments). A position
paper is judged on its argument; here the evidence is the contribution. The concurrent within-task
nulls (2610.05572, 2610.35971, 2611.08285) weaken a position paper whose message is "monitors are
at chance". They weaken an application paper less, because its contribution is the decision the
evidence supports, the ceiling on what any monitor could do (E3) and the lever that does work (E4,
Section 4.3).

## 2. The application

**Who:** teams that run LLM coding agents at scale (CI bots, issue-fixing agents, agent platforms,
benchmark operators). They pay per token and want to cut wasted effort without losing resolve rate.

**The decision they face:** where to spend engineering effort to cut cost:
1. run-level monitors that watch a run and stop it or nudge it (the approach most of the literature
   builds: 21 of 31 papers in our landscape);
2. pre-execution triage of (agent, task) pairs;
3. changing the agent (model, scaffold, effort, provider).

**The paper's question:** for that decision, which lever can save how much, at what loss of
resolve rate, and how should an operator evaluate a monitor before deploying it?

## 3. How the application shapes the science (the track's criterion)

| Scientific choice | Set by the application |
|---|---|
| Problem formulation | The unit a lever acts on. An operator runs one agent on a new task, so the question is within (agent, task), and the decomposition into agent, task, agent x task and run says which unit holds the cost |
| Constraints | A monitor sees only the first k steps of the run in hand, has no solved reference for a new task, and runs online (causal detectors, current and earlier steps only); cost is tokens; resolve must not drop (non-inferiority margin of 4 points) |
| Data | Real agents from public leaderboards (71 configs, 8 datasets) with repeated attempts per task, needed to separate agent from run; live runs on the stock mini-SWE-agent scaffold |
| Methodology | Detectors from how coding agents fail (format errors, exact repeats, re-reads, repeated errors, timeouts, overflow), audited for precision; interventions placed where an operator can place them, in the scaffold's observations |
| Evaluation | Savings at matched resolve loss (the operator's trade-off), AUROC within (agent, task) (the operator's situation), a live A/B with tokens and resolve as primaries, an oracle ceiling (E3) |

Originality, by the track's routes:
- **New problem formulation:** cost control as a choice of unit; monitor evaluation within
  (agent, task); savings at matched loss as the common currency of all levers.
- **New combination of methods:** causal waste detectors, crossed variance decomposition on
  repeated-attempt data, agent-change quasi-experiments with placebos, a pre-registered live
  intervention, a transfer test of a published trained monitor with a positive control, and
  branching to bound any monitor.
- **Domain knowledge built in:** detector families, the scaffold-level interventions, the fact that
  mini-SWE-agent's state is the filesystem (used by E3's replay).
- **New insights into the problem:** waste is set by the agent; the run-level remainder does not
  predict failure; editing what the agent sees made it loop more; triage and agent choice save
  more than any run-level rule.

## 4. New analyses (no GPU), fixed before they are run

None of these has been run. Each writes to `results/app/`.

**A1. Savings at matched loss, one table for every lever** (`scripts/app_levers.py`).
For each dataset with repeated attempts, the compute (tokens; steps where tokens are missing)
saved at resolve loss of 1%, 2% and 5%, with a task-cluster bootstrap:
- waste stop rule vs step cap: existing results (stop_rule*, stop_decomposition.json), within- and
  between-task parts shown separately;
- pre-execution triage of (agent, task) pairs: existing (stop_decomposition.json);
- best monitor so far (M1 at 20 steps, Section 4.4b), turned into a stop rule at the same losses,
  out of fold as before;
- the oracle monitor from E3 (when E3 is done): abort at k when the prefix's branch success rate
  is below a threshold, for the runs E3 branched;
- agent change: for each of the 43 same-task pairs (Section 4.3), the token change and the resolve
  change from the old to the new config. Reported as the share of pairs that cut tokens without
  losing more than 1/2/5 points of resolve, and the median saving in those pairs;
- the live intervention (Experiment 1, E1b): token ratio and resolve difference as measured.
Output: one figure, saving vs resolve loss, one marker per lever.

**A2. The audit recipe: how many runs does it take to rank agents by waste?**
(`scripts/app_audit_size.py`). On SWE-rebench, the CLIs and TB2 (both sets), draw n_tasks in
{10, 20, 30, 50, all} and attempts in {1, 2, 3, 5} (200 draws each, seed 0). Per draw: Spearman
between the agents' waste ranking on the draw and on the full data, and the share of agent pairs
whose waste differs by at least 1 point on full data that the draw orders correctly. The
recommendation is the smallest budget (tasks x attempts) with median Spearman >= 0.9 and correct
ordering >= 0.95 on every dataset. Same for resolve rate, for comparison (we expect it to need
more runs, since its task share is large).

**A3. Waste in tokens (not dollars; changed 2026-12-24 at the user's request).** Every cost number
in the paper is in tokens: wasted tokens per run and per 1,000 tasks, and the wasted share of all
tokens, per config, from `results/wasted_tokens*` (exact counts on Terminal-Bench, the validated
estimator elsewhere) and from A6 for the live runs. Token counts do not depend on prices that
change and differ by provider. The existing price-weighted "cost share" (input 1, cached 0.1,
output 5) stays in the appendix as a sensitivity, without dollar figures.

**A4. Concurrent papers' quantities on our data** (from docs/novelty_plan.md, still planned):
the difficulty oracle's pooled vs within-task AUROC (2610.05572), and the within/between split of
restart gains (2610.35971), per dataset.

**A5. The operator's checklist and tool.** No new measurement: `drw-waste` (README, tests),
`release/` (labels for 124,691 runs, splits, `eval_within.py` that reproduces the pooled vs
within-(agent, task) gap) become the paper's artifact. Public release stays the user's call.

**A6. Live-run extras on the pod** (`scripts/app_live_extras.py`, tests in
`tests/test_app_live_extras.py`). For runs/exp1, runs/exp1_sens, and later runs/exp1b and the E4
cells: exact wasted tokens per arm and per detector (from per-call usage in the trajectories); the
intervene-minus-control difference in wasted tokens; for the control arm (one agent on fixed
infrastructure) the within-task AUROC of waste for failure and the task vs run share of waste and
of pass/fail. It also recounts tokens including calls that ended in a model-format error: their
usage is stored on the feedback message, and the runner's totals (results.jsonl) sum assistant
messages only, so those calls are missing from Experiment 1's token totals in both arms. The
pre-registered token ratio stays the primary as computed; the all-calls ratio is reported next to
it as a check.

## 5. GPU experiments (unchanged; their role in the new paper)

| Experiment | State | Role in the application paper |
|---|---|---|
| Experiment 1 (gpt-oss-20b, 990 runs) | Done | The obvious cheap run-level fix, tested live: no token saving, more waste |
| E1b (gpt-oss-120b, same design) | Main run going (267/990 on 2026-12-24; resolve 0.079, format exits 35%) | Whether that answer depends on the agent; 120b's own format-exit rate (34%, all model-side) |
| N3 (StopLoss transfer) + positive control | Done | An operator cannot take a published trained monitor to another scaffold: AUROC 0.52-0.54 vs 0.87 on its own data |
| E3 (branching at k = 5/20/40) | e3_20b done 2026-12-26: reversal case (A*_20 0.71-0.74, waste monitor ~0.5; results/e3_20b/README.md); e3_120b after E1b on pod 1 | The ceiling for any monitor: how much of the outcome is decided by step k |
| E4 (20b low/high effort, Gemma) | Configs ready; on pod 2 after e3_20b | The agent lever measured with everything else fixed, on the operator's own infrastructure |

Order (two pods since 2026-12-24): pod 1 E1b then e3_120b; pod 2 e3_20b then the E4 cells. If time runs out,
E4's 20b-high and Gemma cells are cut first; E3 is not cut. The application case needs E3 and at
least one E4 effort cell.

## 6. Inventory: every result so far and its place in the new paper

Section numbers refer to the outline in Section 7. "A" = appendix.

| Result (source) | Numbers | New place |
|---|---|---|
| Datasets: 8 public sets, 71 configs, ~125k runs (draft 3; data/, scripts/build_*) | Table in draft 3 | 3 |
| Waste definition, 6 causal detectors, comparison with other definitions (draft 2) | Definitions table | 2, 3 |
| Label audits: first pass 240 steps, CLI 173, recheck kappa 0.79, v2 held-out 314 (results/labelling*) | precision >=0.94 FE/ER; v2 0.87-0.91; recall ~0.3 | 3, A |
| Per-file redundancy variant (waste_sensitivity.json) | 93% of extra flags waste; AUROC moves <= 0.01 | A |
| Waste in tokens (wasted_tokens*) | 7.8% of 156B tokens; 7-11% common scaffolds, 2-4% CLIs, 3-11% TB2; estimator Spearman 0.99; price-weighted cost share | 1, 4.1 (A3: tokens; cost share in A) |
| Variance components v1/v2, pass/fail mirror (agent_level/variance_components.json, latent_passfail.json) | agent 0.18-0.75, task 0.01-0.06; pass/fail task 0.24-0.62 (logit 0.50-0.81) | 4.2 |
| Robustness: run length, outliers, overflow dropped, benchmark factor (agent_level/*) | agent 0.43 vs 0.05; 0.25 vs 0.04; model 0.45 vs benchmark 0.002 | 4.2, A |
| Split-half reliability of agent waste | 0.98-0.99 | 4.2 and 6 (audit recipe, with A2) |
| Small-budget ranking: waste on few tasks vs held-out resolve (agent_level.json, small_budget) | as in agent_level.json | 6, next to A2 |
| Difficulty invariance, v1 and v2 (difficulty_v2.json) | 7.7% vs 7.6%; hard-task excess <= 0.3 SD | 4.2 |
| Within-config task share (within_config_task_share.json) | 0.25-0.45 | 4.2 |
| 43 agent-change pairs, placebo, provider (agent_changes*) | 31/43 (29 v2); upgrade -42 pts; placebo 0.1; provider 1.1 | 4.3 (the agent lever) and A1 |
| Waste vs capability across agents | rho -0.69 (71 configs), -0.72 (35 models) | 4.3 |
| Opus 4.8 effort ladder (CLIs) | waste 7.7% -> 1.2%, resolve 53.6% -> 63.2% (low -> xhigh) | 4.3 |
| Same model, different harness on TB2 (results/tb2h) | resolve moves 13-19 pts, no consistent waste link | 4.3, A |
| Control levels, 4 AUROCs on 8 datasets (extras/control_levels.json) | 0.53-0.73 same task; 0.48-0.53 same agent and task | 5.1 (why pooled numbers mislead an operator) |
| Pooled within-(agent, task) null (run_level_null.json) | 0.505 [0.494, 0.514] v1; 0.515 v2; 0.510 length-partialled | 5.1 |
| Recall ceiling (recall_ceiling.json) | perfect-recall detector <= 0.53-0.54 | 5.1, threats |
| Prefixes on OpenHands; exact repeats OR 1.26 per SD (results/oh) | 0.49-0.51; real but weak | 5.1, A |
| Conditional logit with task strata, model FE (results.json, REPORT) | as in REPORT | A |
| Learned monitors M1-M4, S1-S4, positive control (results/learned_monitor) | 0.491-0.507 at 10/20 steps; planted 0.536 recovered | 5.2 |
| LLM judge SWE-rebench and TB2 (results/llm_judge*) | within-pair 0.523 / 0.517; pooled 0.617 / 0.816 | 5.2 |
| N3 StopLoss transfer + control (results/n3*, release n3-stoploss-v1) | pooled 0.52-0.54; held-out repos 0.57-0.59; control 0.865 | 5.2 |
| Reference-signal boundary (reference_signal.json) | full run +0.06 to +0.16 on 6/7; prefixes <= 0.04 | 5.3 |
| Failed vs solved waste before the first edit (extras) | gap appears late: 0 to +3.1 pts | 5.3 |
| Attempt similarity and pass@5; cross-task proxy (extras) | no; 2 of 6 datasets | A |
| Stop rules vs step cap, per dataset (stop_rule*, *_stop_bootstrap.json, cli_*, rebench_*) | Python CLIs +10.3 at 2%; TB2 -9.5 at 1%; OH +0.25 | 5.4 and A1 |
| Stop-rule decomposition; triage (stop_decomposition.json) | within-task ~1 pt n.s.; triage 10-36% at 1% | 5.4 and A1 |
| Offline replay of interventions (intervention_replay*) | 4.9% context removed; up to 22.7% loop-prone | 5.5 (offline promise) |
| Masking wasted outputs vs ACON (extras/peak_context_per_config.csv) | peak context -1 to -12% (oracle 2-16%) vs 26-54% | 5.5, A |
| Experiment 1 primaries, behaviour, heterogeneity (results/exp1/summary.md) | ratio 1.027 [0.938, 1.125]; resolve -0.8 [-4.0, +2.2]; waste +4.18; recurrence 0.24/0.14, 0.67/0.32, 0.11/0.16; terciles 1.32 / 0.87 | 5.5 |
| Experiment 1 sensitivity (results/exp1_sens/summary.md) | 1.030 / 1.050; NI met in A and B, not claimed | 5.5 |
| Experiment 1 live extras (A6, results/app_live/) | wasted 11.7% of tokens (control), 15.4% (intervene), +95k/run; all-calls token ratio 1.025 [0.937, 1.121]; live within-task AUROC 0.606 [0.493, 0.704] / token share 0.627 [0.521, 0.727] on 28 tasks; post hoc: format-flag rate 0.704, waste without format errors on submitted runs 0.500 (format errors are the explicit exception) | 4.1, 5.1 (reported as is, with the post-hoc check), 5.5 |
| Experiment 1 parse-error handling change (decisions 2026-12-21) | 27 attempts; 26 tasks rerun | 5.5, A |
| E1b pilot and serving notes (decisions 2026-12-23/24) | pilot resolve 5%; format exits 30-34%, 0 server parse errors | 5.5 (when E1b ends), A |
| Landscape, 849 -> 203 -> 31 (results/landscape) | 21 pooled; 5 within; none per agent | 2 and 6 (evaluation practice an operator meets) |
| Literature check (docs/related_work.md, results/lit) | 35 read in full | 2 |
| Alternative views AV1-AV5 (draft 6) | as written | 7 (threats to validity and alternative explanations) |
| Recommendations R1-R5 (draft 7) | as written | 6 (operator playbook) |
| Limitations (draft 8) | as written | 8 |
| ICML position-paper analysis (docs/icml_position_analysis.md) | - | not used in the application paper; kept |
| Customer tool `drw-waste`, release/ (README, tests) | 160/160 labels match pipeline | 6 (artifact), A |

If a result is found later that this table does not list, it is added here before the draft is
changed.

## 7. Outline of `docs/paper/draft_app.md`

Working title: **"Where Should Cost Control for LLM Coding Agents Act? Wasted Effort Belongs to the
Agent, Not the Run"** (alternatives: "Run-Level Monitors Cannot Pay for Themselves: ...").

1. **Introduction.** The operator's problem (token cost, waste 5-11% of tokens on open
   leaderboards); the three levers; the paper's answer and the numbers that support it.
   Contributions as in Section 3 of this plan.
2. **Problem formulation and related work.** The unit question; savings at matched loss;
   definitions of waste; the two camps and the concurrent nulls, compared point by point (A4).
3. **Setting, data and measurement.** Datasets, detectors, audits, variance components, the live
   setup.
4. **Where the cost lives.** 4.1 how much is wasted (tokens: A3, A6); 4.2 waste is set by the
   agent; 4.3 the agent lever (agent changes, placebo, provider, effort, E4).
5. **What run-level monitoring can and cannot buy.** 5.1 the within-(agent, task) null; 5.2 better
   monitors (learned, LLM judge, StopLoss transfer); 5.3 where run-level signal exists; 5.4 stop
   rules vs triage; 5.5 acting live (Experiment 1, E1b); 5.6 the ceiling for any monitor (E3).
6. **Decision guidance for operators.** The A1 lever table and figure; the audit recipe (A2); the
   monitor-evaluation checklist (within (agent, task), permutation null, repeated attempts, test on
   the target scaffold); the tool and release.
7. **Threats to validity and alternative explanations.** AV1-AV5, rewritten as threats.
8. **Limitations.** Draft Section 8, plus: public benchmark agents, not production traffic
   (production logs would need the owner's approval); one scaffold in the live tests; model-based
   label audits.
9. **Conclusion.**

## 8. What reviewers on this track will push on, and the answer

| Concern | Answer in the paper |
|---|---|
| "Mostly a negative result" | Section 6 is actionable: which lever, how much, how to audit agents (A2), how to test a monitor; E4 and the agent-change pairs give the positive lever |
| "Benchmarks are not a real deployment" | Leaderboard agents are real products and scaffolds run as deployed; the live runs are on a stock scaffold; production data is named as a limitation |
| "The concurrent papers already found the null" | They test particular monitors; we bound any monitor (E3), explain why (waste is an agent trait), test a fix live on two agents, and give the decision |
| "Effects are model-specific" | 71 configs, 8 datasets, three task families; live tests on two models (E1, E1b) |
| "Cost numbers are fragile" | Cost is in tokens, counted exactly where logs allow and checked against exact counts elsewhere; no dollar figures |

## 9. Order of work (no GPU, alongside the pod)

1. A6 on the pod (exp1, exp1_sens) now; A1 and A2 on existing data (scripts, tests, results/app); A3 token tables.
2. ~~E3 code and the `e3` campaign~~ done 2026-12-24 (running on pod 2; fidelity diagnostics and
   the post-hoc state-faithful row set in docs/novelty_plan.md).
3. E1b-vs-E1 comparison and E4 analysis scripts, before those results arrive.
4. `docs/paper/draft_app.md` from the outline, filling sections from the inventory; E3/E4 sections
   marked pending until their results arrive.
5. Keep docs/STATUS.md, docs/decisions.md and docs/venue_assessment.md current.
