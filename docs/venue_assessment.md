# Venue and contribution assessment (2026-12-17)

Purpose: decide what this work is, which venue category fits, and which results are still needed.
No paper formatting until this is settled.

## 1. The three detector "novelties": honest status

| Claimed novelty | Status | Strength as a contribution |
|---|---|---|
| Two new waste types (malformed/rejected tool calls; hung commands) | Format errors: precision ≥0.94 in both label passes and held-out. Hung commands: first timeouts are **not** reliably waste (precision 0.32); v2 keeps only repeated timeouts, which are rare. Wink (2602.17037) already tracks tool-call failures as misbehaviour. | **Weak.** One solid type, partly prior art. |
| Detector-level validation | Done per detector: 413 steps × two blind passes (κ = 0.79), plus a 314-step held-out sample for v2 (precision 0.91, recall ≈ 0.3). All labels are by a model, not by people. | **Moderate.** Needs a human label sample to count. |
| Causal and online | True by construction (rules use only current and earlier steps). Never demonstrated in a live loop. Our own result is that online run-level use does **not** predict failure. | **Weak, and in tension with the thesis.** Its real value: no outcome leakage, so it is a valid measurement. |

**Conclusion:** the detectors are supporting infrastructure, not the headline. Rule-based,
action-level waste detection already exists (2609.30725). A reviewer will not accept them as the
main novelty.

## 2. What is actually strong

1. **Scale and design:** 125k runs, 71 configs, 8 datasets, 7 with repeated attempts, which
   separates agent, task and run.
2. **Waste is agent-level and pass/fail is task-level.** Agent 0.18–0.75 vs task 0.01–0.06 (v2).
   Holds under v1, v2 and the high-precision rules.
3. **A tight run-level null:** pooled within-(agent, task) AUROC 0.505 [0.494, 0.514] (v1);
   0.510 [0.498, 0.520] (v2, with run length partialled out). A perfect-recall detector would reach
   at most about 0.535 under missing at random.
4. **Agent changes move waste and reruns do not.** 29–32 of 43 pairs move it; the placebo is null.
5. **Landscape:** 21 of 31 papers evaluate pooled; none reports a signal's level per agent.
6. **Positive, usable results:**
   - Pre-execution skipping of (agent, task) pairs beats waste stop rules by 13–30 points.
   - Ranking agents with few tasks: with 10 tasks, ranking by waste predicts held-out resolve as
     well as resolve itself does, or better, on SWE-rebench (0.73 vs 0.67), SWE-rebench
     multilingual (0.91 vs 0.76) and the CLIs (0.37 vs 0.22). It does worse on SWE-bench Verified
     and Terminal-Bench.
   - Same-task reference signal: excess of +0.06 to +0.16 over the null on the full run.

This is an **empirical evaluation-methodology** contribution: "run-level failure signals in coding
agents mostly identify the agent; here is the protocol that exposes it, and the bound."

## 3. Category fit

| Category | Fit now | Main risk | What would make it fit |
|---|---|---|---|
| **Position track (ICML)** | Medium-low. The stance ("evaluate within agent and task; report waste per agent") is narrow and reads as a protocol fix. The body is mostly empirical. | "Not a position, just an analysis"; or "obvious once stated". | A broader stance, e.g. "agent-trajectory benchmarks must publish repeated attempts, and failure-prediction claims without within-(agent, task) evaluation should not be accepted", backed by the landscape. |
| **Main track, empirical / evaluation paper (ICML)** | **Best fit, after 2–3 more results.** | "Negative result on hand-crafted features; a learned or LLM monitor would work." | (a) Re-evaluate learned and LLM-judge monitors under the protocol and show they collapse too; (b) human label validation; (c) release of the protocol, labels and code. |
| **Industry / applied track** | Plausible, but not at ICML: I don't know of an ICML industry track. Candidates: KDD Applied Data Science, MLSys, ACL/EMNLP/NAACL industry tracks. | Needs a deployment-style story: dollars, latency, operator decisions. | Cost accounting in dollars per agent; a triage policy evaluated as a deployable system; ideally one live intervention showing that cutting agent-level waste lowers cost at equal resolve. |

**Recommendation:** retarget to the **ICML main track as an empirical/evaluation paper**. Keep a
short version of the position as the discussion section. Keep the industry version as a fallback
built from the same evidence plus the cost and intervention results.

## 4. Results still needed (ordered by value for the main track)

| # | Result | Why reviewers need it | Feasible here? |
|---|---|---|---|
| N1 | **Learned monitor under the protocol:** train a sequence or feature model (e.g. gradient boosting on step features, a small transformer over action sequences) on training tasks; report pooled vs within-(agent, task) AUROC on held-out tasks. | Kills "your features are too simple". Turns the null into a general claim about run-level monitors. | **Done (2026-12-17):** within-(agent, task) 0.495–0.503 at 10/20 steps for all four monitors; full-run excess is abnormal termination; positive control recovers a planted 0.536. Order-aware follow-up (N1b: sequence GBM, MLP, n-gram GBM, pairwise n-gram) 0.491–0.504 at 20 steps. |
| N2 | **LLM-judge monitor under the protocol:** a model reads the prefix and predicts failure; pooled vs within. | The landscape's strongest pooled results use learned or LLM monitors. | **Done on a sample (2026-12-17):** 450 SWE-rebench runs, LLM judge at step 20: within-pair 0.523 [0.453, 0.593] vs pooled 0.617 [0.524, 0.708]. Replicated on Terminal-Bench (N2b, 360 runs at step 10): within-pair 0.517 [0.433, 0.604] vs pooled 0.816. At scale it needs a GPU for gpt-oss-20b. |
| N3 | **Re-score published monitors' own setups:** where papers release predictions or code (PrefixGuard, FailFast-RestartSmart), recompute within-(agent, task). | Shows that published claims shrink, which is the most persuasive result. | **Checked (2026-12-17): not feasible here.** AgentStop (2605.15206) releases data with one run per task (SWE-bench, Q&A), so within-(agent, task) is undefined. StopLoss (2610.25525) releases 7B LoRA monitors and training windows, not scores. **Done (2026-12-23): no transfer.** StopLoss seed 0 on 62,412 windows: pooled AUROC 0.52-0.54, all intervals include 0.5, so by the pre-registered rule the within-group values (0.50-0.51) are uninformative. Without its training repositories: pooled 0.57-0.59, within 0.51-0.53. Positive control: AUROC 0.865 on its own training windows, so the null is domain shift, not a pipeline fault. The others release no code or predictions. |
| N4 | **Human label validation:** 2 annotators × about 150 steps (start with the 55 disagreements). | Every label is currently by a model; κ between two model passes is not human agreement. | **Needs you or annotators.** |
| N5 | **Intervention:** change the agent (scaffold fix for format errors or repeats) and show lower waste, lower cost and unchanged resolve. | Causal support for "fix the agent, not the run". | **Done (2026-12-22), negative:** 990 runs, gpt-oss-20b, mini-SWE-agent; detector-triggered notices give token ratio 1.03 [0.94, 1.13], resolve −0.8 pts [−4.0, +2.2] (non-inferiority not shown in the primary; shown in both sensitivity datasets), flagged waste +4.2 steps/run. One weak model (12% resolve). |
| N6 | **Release:** per-run waste labels for all 125k runs, the within-(agent, task) evaluation harness, and the splits. | A main-track evaluation paper is stronger with a reusable artefact. | **Done (2026-12-17):** `release/` holds per-run v1/v2 labels and token waste for 124,691 runs, a canonical task split, and a standalone harness that reproduces the pooled null (0.505 / 0.515). Public release awaits your decision and a source-licence check. |
| N7 | **Cost accounting in dollars per agent** (for the industry variant). | Industry tracks want operator-facing numbers. | Token shares done (7.8% of 156B tokens direct; per config 0.2–57%). Dollar figures need per-model price lists; deprioritised for the main track. |

N1 and N6 can start now. N2 can start on a sample. N4 and N5 need you or hardware.

## 5. Reframed contributions (main-track version)

1. A protocol for evaluating run-level failure signals of agents: within (agent, task), against a
   permutation null, with a pooled bound. Plus evidence from a 31-paper landscape that most
   evaluations skip it.
2. A large-scale variance decomposition showing that waste is an agent trait and pass/fail a task
   trait. This explains why pooled monitors look good.
3. Bounds: hand-crafted, learned (N1) and LLM (N2) monitors stay within about 0.03 of chance once
   agent and task are fixed. Only same-task references on finished runs carry signal.
4. What does work: agent-level waste as a cheap evaluation metric, and pre-execution triage.
5. Validated causal detectors and released labels (supporting).

## 6. Update 2026-12-23

N1, N2, N5 and N6 are done; N3 is running; N4 (human labels) is still open and is now the largest
gap a reviewer can name. N5 came out negative: the intervention did not save tokens and increased
flagged waste. It fits the thesis ("acting on the run does not pay") but weakens the practical
recommendation, since the one scaffold fix we tried live did not work.

N3 update (2026-12-23): no transfer. The "published monitor collapses within (agent, task)" result
is not available from StopLoss; the branching experiment E3 (docs/novelty_plan.md) carries the
"better monitor" argument instead.

## 7. Update 2026-12-24: application-driven track

Target changed from the position framing to the application-driven track (docs/application_track_plan.md). Reason: the contribution is empirical and its design follows the operator's cost-control problem (unit of the lever, online prefix-only monitors, savings at matched resolve loss, live A/B). The case depends on E3 (ceiling for any monitor) and at least one E4 effort cell (agent lever on fixed infrastructure); without them the paper reads as a negative result.
