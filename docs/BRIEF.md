# Wasted effort in LLM agent runs: project brief

*2026-12-18. This document summarizes the whole project. Each number cites a results file; full
detail is in `docs/REPORT.md` (analysis log), `docs/paper/draft.md` (paper draft) and
`docs/decisions.md` (every design decision, dated). The step-by-step commands are in `README.md`.*

**Contents**
1. Summary
2. Existing approaches to identifying waste
3. What we built and did
4. Results (paper material)
5. Using it on your own agent runs (customer tool)
6. The paper: claim, contributions, status
7. Limitations
8. Where everything is

---

## 1. Summary

**The question.** LLM coding agents waste effort. They repeat commands, re-read files they have
just read, send malformed tool calls and retry the same failing command. We asked three things:
- How much effort is wasted, and what does it cost?
- Who or what causes it: the agent, the task, or the particular run?
- Does waste in a run warn that this run will fail?

**What we did.** We wrote rule-based, causal waste detectors. Each rule uses only the current and
earlier steps, so it can run live. We audited them against blind labels (held-out precision 0.91)
and applied them to **124,691 public trajectories**:
- 8 datasets and 3 task families: SWE-bench Verified, SWE-rebench (Python and multilingual),
  vendor CLIs, Terminal-Bench 2 and the OpenHands corpus;
- 71+ agent configurations;
- mostly 5 or more attempts per (agent, task).

**What we found.**
1. **Waste is common and costs money.** About 7.8% of 156B tokens go directly to wasted actions.
   By dataset it is 2–11%; by agent configuration, 0.2% to 57%.
2. **Waste is a trait of the agent, not of the run or the task.**
   - The agent (model + scaffold + effort + provider) explains 0.18–0.75 of the variance in run
     waste. The task explains 0.01–0.06.
   - Pass/fail is the mirror image: task 0.24–0.62, agent 0.00–0.13.
   - Changing the agent moves its waste. Rerunning the same agent does not.
3. **Waste in a run does not predict whether that run fails** once the agent and the task are held
   fixed. Within-(agent, task) AUROC is 0.505 [0.494, 0.514], pooled over seven datasets.
   - Learned monitors on about 60 features score at chance too, as do sequence models and an LLM
     judge (0.50–0.52).
   - The same monitors look good pooled (0.57–0.82), because pooled evaluation mostly identifies
     the agent and the task.
4. **The literature mostly misses this.** Of 31 papers that evaluate run-level failure signals,
   21 evaluate pooled across agents and tasks, and none reports waste per agent.

**What that means in practice.**
- **For a team running agents:** measure waste per agent configuration and fix it there, with a
  better model, scaffold or settings. A live "this run is wasting, so it will fail" alarm does not
  work. Waste rate is still a good cost metric and a good basis for comparing configurations.
- **The customer tool does this.** `drw-waste` reads agent trajectories and reports wasted steps,
  their rule, and the share of output and cost they account for (Section 5).

---

## 2. Existing approaches to identifying waste

### 2.1 What "waste" means in prior work

The literature uses "waste" in three senses:
- **removable tokens** (the money view);
- **unneeded actions** (the behaviour view);
- **stale context** (the memory view).

| Work | What counts as waste | Unit | How it is detected |
|---|---|---|---|
| Waste Your Money (arXiv 2611.07238) | Content removable without changing the outcome: restated text, duplicate fetches, padding | Output-token spans, mostly reasoning | LLM judge, checked by deletion and re-execution |
| Cost-inefficient behaviours (2609.30725) | Re-reads covered by an earlier read; near-duplicate scripts; test re-runs with no patch change | Actions, segmented at patch changes | Rules |
| TACT (2605.05980) | "Overacting": re-reading files, repeating searches | Actions | Probes on model activations |
| Overthinking (2502.08235) | Too much reasoning relative to acting | Whole run | Score per run |
| Wink (2602.17037) | Misbehaviours: loops, tool-call failures | Run events | Classifier on production traffic |
| AgentDiet (2509.23586), TraceLite (2610.28612) | Useless, redundant or expired context | Context tokens | Trimming the context; no waste labels |
| ACON (2510.00615), reasoning-forgetting (2609.29875) | Compressible observations or old reasoning | Context tokens | Learned or training-free compression |
| AgentProcessBench (2603.14465) | Unhelpful steps in tool agents | Steps | 8,509 human step labels on 1,000 trajectories |
| **This project** | A step that yields no usable information or progress: it was not executed, it re-fetches unchanged information, or it repeats a failure unchanged | Actions | Causal rules, audited by blind labels |

### 2.2 Approaches to using waste or behaviour as a failure signal

| Approach | Examples | How it is evaluated | Typical claim |
|---|---|---|---|
| Waste or behaviour counts as predictors | 2611.07238, 2502.08235, TACT | Pooled across models or tasks | Failed runs waste more |
| Learned early-failure monitors | PrefixGuard (2605.06455), FailFast-RestartSmart (2608.03222), StopLoss (TIGER-AI-Lab; 7B LoRA) | Pooled AUROC, up to 0.94 | Stop doomed runs early |
| LLM-as-judge monitors | Various production monitors; AgentStop (brave-experiments) | Pooled | A judge can spot failing runs |
| Difficulty-controlled studies | 2602.11619, 2610.22031, 2612.09388 | Task-level or difficulty bands | Signal survives difficulty |
| **Within-task controlled studies** | 2610.05572, 2610.35971, 2611.08285, 2604.02547, 2610.18614 | Same task (some also same model) | **No signal: AUROC 0.50–0.55** |
| Same-task reference comparisons | 2602.19008, 2610.19614 | Run compared with solved runs of the same task | Signal exists, but needs references a new task does not have |

The two camps measure different things. Pooled studies detect weak agents and hard tasks;
controlled studies ask about the run. This project measures both on the same data and shows where
the signal goes (Section 4).

### 2.3 How our detectors differ

Closest prior work is 2609.30725: action-level and rule-based. Ours adds:
- **Causal and online:** each rule sees only the current and earlier steps.
- **No model in the loop:** cheap enough for 125k runs, and reproducible.
- **Broader coverage:** it also covers rejected or malformed tool calls and hung commands.
- **Audited per detector:** precision and recall against blind labels.
- **Converted to tokens:** exact token counts on Terminal-Bench, estimates elsewhere.

It does not judge waste inside reasoning text, which is the target of 2611.07238. Full comparison:
`docs/related_work.md`.

---

## 3. What we built and did

### 3.1 Data (all public)

| Tag | Benchmark / corpus | Agent scaffold | Configs | Tasks | Attempts per (agent, task) | Runs | Source (pinned) |
|---|---|---|---|---|---|---|---|
| swebench | SWE-bench Verified (Python issue fixing) | mini-SWE-agent (bash only) | 44 | 500 | 1 | 21,998 | SWE-bench/experiments @ 40f164d5, `swe-bench-submissions` S3 |
| rebench | SWE-rebench (Python) | common SWE-style scaffold | 28 | 110 | 5 | 15,388 | HF `nebius/SWE-rebench-leaderboard-trajectories` (CC-BY-4.0) |
| rebench_ml | SWE-rebench multilingual (Go, Java, Python, Rust, TS) | same | 13 | 111 | 5 | 7,215 | same |
| cli | SWE-rebench Python | Claude Code, Codex CLI, Cursor CLI, Junie | 8 | 110 | 2–5 | 3,080 | same |
| cli_ml | SWE-rebench multilingual | vendor CLIs | 3 | 111 | 5 | 1,665 | same |
| tb2 | Terminal-Bench 2.0 (terminal tasks) | Terminus-2 | 8 | 89 | 5 | 3,510 | HF `harborframework/terminal-bench-2-leaderboard` |
| tb2h | Terminal-Bench 2.0 | 11 other harnesses | 11 | 89 | 5 | 4,841 | same |
| oh | SWE-rebench tasks | OpenHands, one open-weights model | 1 | 6,306 | about 10.6 | 66,994 | HF `nebius/SWE-rebench-openhands-trajectories` (CC-BY-4.0) |

**Total: 124,691 runs and about 7.1M labelled steps.** A *config* (agent) is a model with a
scaffold, an effort setting and a serving provider. Each dataset has a parser in `src/drw/`
(`parse.py`, `rebench.py`, `cli.py`, `tb2.py`, `tb2_tools.py`, `openhands.py`). Each parser maps
the log onto one step format: command, output, exit code, flags.

### 3.2 Waste detectors (`src/drw/waste.py`)

| Rule (v2, used by the tool) | Fires when |
|---|---|
| format_error | The scaffold rejected the reply: no runnable command, or a malformed tool call |
| exact_repeat | The same command as before, no effective edit since, and the same output (timings and addresses masked) |
| repeated_error | A failing command that is near-identical to an earlier failure (token Jaccard ≥ 0.6; commands with inline code must be identical), with the same error signature and no effective edit in between |
| redundant_view | A read or search of ≥ 5 lines, ≥ 80% already shown for that file since its last successful edit |
| timeout | A command near-identical to one that already timed out, with nothing changed (the first timeout is information, not waste) |
| *rerun_unchanged* (reported separately, not counted) | A test or script re-run with no effective change since its last run. Precision was too low to count as waste |

- **v1** was the pre-specified rule set: six rules, including output_overflow, a simpler
  repeated_error, and any timeout. It is kept for the pre-registered analyses.
- **v2** was designed on 413 audited steps and then evaluated on a fresh held-out sample.

### 3.3 Detector validation (blind label audits)

All labels came from Claude (subagents blind to flags and strata). No human labelled them; a human
audit is the main open validation item.

| Audit | Steps | Result |
|---|---|---|
| First audit (`results/labelling/`) | 240 | v1 precision ≥ 0.95 for format_error, exact_repeat, redundant_view, timeout; repeated_error 0.45; output_overflow 0.00 (not waste) |
| CLI audit (`results/labelling_cli/`) | 173 | Found and fixed two timeout-mapping bugs; per-file redundancy flags 93% waste |
| Full-run re-check at higher reasoning effort (`results/labelling_recheck/`) | 413 | κ = 0.79 with the first pass |
| **Held-out v2 audit** (`results/labelling_v2/`) | 314 | **v2 precision 0.91 (v1: 0.79), recall 0.32**; per benchmark: SWE-bench 0.996, SWE-rebench 0.93, CLI 0.66 |

Recall is about 0.3, so all waste prevalence and cost numbers are **lower bounds**.

### 3.4 Analyses run

| # | Analysis | Script(s) | Output |
|---|---|---|---|
| 1 | Prevalence and cost per dataset and config | `analyze.py`, `analyze_rebench.py`, `wasted_tokens.py` | `results/*_results.json`, `results/wasted_tokens.json` |
| 2 | Variance decomposition: agent vs task vs run, for waste and pass/fail | `agent_level.py`, `latent_passfail.py` | `results/agent_level/variance_components.json` |
| 3 | Waste vs task difficulty | `agent_level.py`, `difficulty_v2.py` | `results/agent_level/difficulty_v2.json` |
| 4 | Agent-change quasi-experiment (43 config pairs) and placebo reruns | `agent_experiments.py`, `agent_changes_v2.py` | `results/agent_level/agent_changes*.csv` |
| 5 | Run-level failure prediction at four control levels | `control_levels.py`, `run_level_null.py` | `results/agent_level/run_level_null.json` |
| 6 | Waste-based stop rules and their decomposition | `rebench_stop_bootstrap.py`, `stop_decomposition.py` | `results/*stop*` |
| 7 | Learned monitors M1–M4 (about 60 features, out of fold) | `learned_monitor.py` (+ `_fullrun_diag`, `_power`) | `results/learned_monitor/summary.json` |
| 8 | Order-aware sequence monitors S1–S4 | `sequence_monitor.py` | `results/learned_monitor/sequence_summary.json` |
| 9 | LLM judge on SWE-rebench (450 runs) and Terminal-Bench (360 runs) | `build_/score_llm_judge(_tb2).py` | `results/llm_judge*/scores.json` |
| 10 | Same-task reference signal | `reference_signal.py` | `results/agent_level/reference_signal.json` |
| 11 | Landscape of 31 papers: how they evaluate | `landscape_*.py` | `results/landscape/` |
| 12 | Public release of run-level labels + evaluator | `build_release.py` | `release/` |
| 13 | Customer tool and its consistency check | `src/drw/analyze.py`, `check_analyze.py` | Section 5 |

Every analysis design was written into `docs/decisions.md` before its results were seen.
Splits are by task (seeded hash), and nothing was tuned on test folds.

---

## 4. Results (paper material)

### 4.1 Prevalence and cost

Wasted share of steps, v2 final rules:

| Dataset | Steps wasted (v1) | Steps wasted (v2 final) | Runs with any v2 waste | Tokens wasted, direct (method) |
|---|---|---|---|---|
| SWE-bench Verified | 9.0% | 7.4% | 58% | 11.2% (estimate) |
| SWE-rebench | 7.9% | 8.8% | 76% | 7.2% (estimate) |
| SWE-rebench multilingual | 10.5% | 10.6% | 69% | 8.8% (estimate) |
| Vendor CLIs | 3.2% | 2.8% | 47% | 2.0% (estimate) |
| Vendor CLIs multilingual | 6.6% | 5.4% | 48% | 3.8% (estimate) |
| Terminal-Bench, Terminus-2 | 11.8% | 5.2% | 31% | 10.7% (exact) |
| Terminal-Bench, other harnesses | 5.1% | 2.4% | 31% | 5.2% (exact) |
| OpenHands corpus | 5.0% | 4.4% | 88% | n/a |

- **Overall:** 12.2B of 156B tokens (7.8%) go directly to wasted actions. The upper bound, which
  also charges re-reading the wasted text in later context, is 4.5–28%.
- **Dollars:** on SWE-bench Verified, waste directly costs $530 of $6,918 (7.5%); on SWE-rebench,
  $600 of $12,250 (4.9%).
- **By configuration:** from 0.2% (Junie) to 38–57% for the weakest open models.
- Exact token counts (Terminal-Bench) validate the estimator: per-run Spearman 0.99, pooled
  ratio 1.01–1.09.

### 4.2 Waste belongs to the agent; pass/fail belongs to the task

Random-effects ANOVA on balanced config × task × attempt cubes, rank-transformed waste, 95%
half-sample intervals (`results/agent_level/variance_components.json`).

| Dataset | Waste v2: agent | Waste v2: task | Pass/fail: agent | Pass/fail: task |
|---|---|---|---|---|
| SWE-bench Verified | 0.30 [0.20, 0.41] | 0.05 | 0.06 | 0.51 |
| SWE-rebench | 0.50 [0.35, 0.66] | 0.04 | 0.06 | 0.47 |
| SWE-rebench multilingual | 0.75 [0.53, 0.96] | 0.02 | 0.10 | 0.37 |
| Vendor CLIs | 0.18 [0.02, 0.35] | 0.06 | 0.00 | 0.62 |
| Vendor CLIs multilingual | 0.56 [0.01, 1.00] | 0.01 | 0.01 | 0.52 |
| Terminal-Bench, Terminus-2 | 0.40 [0.11, 0.68] | 0.05 | 0.07 | 0.46 |
| Terminal-Bench, other harnesses | 0.24 [0.02, 0.46] | 0.06 | 0.13 | 0.24 |

This holds on the logit scale, with run length removed, with outlier configs dropped, and with
benchmark as a factor. Split-half reliability of an agent's waste is 0.98–0.99.

### 4.3 Waste barely follows difficulty; changing the agent moves it

- **Difficulty:** hard and easy task halves get almost the same waste (SWE-rebench 7.7% vs 7.6%).
  Agent rankings agree across the halves (ρ = 0.86–0.995). Under v2 the hard half wastes up to
  +1.1 points more, at most 0.3 SD of agent differences.
- **Agent changes:** 31 of 43 single-change config pairs move waste significantly (29 under v2).
  - Model upgrades cut it by up to 42 points.
  - Scaffold swaps move it both ways.
  - Effort is the weakest lever.
- **Placebo:** two independent runs of the same agent differ by 0.1 points [−0.8, +0.5].
- **Across agents,** waste and capability correlate at ρ = −0.69 over 71 configs.

### 4.4 The run-level remainder does not predict failure

AUROC for failure (`results/agent_level/run_level_null.json`, `results/learned_monitor/`,
`results/llm_judge*/`). Intervals are 95% (dataset, task) cluster bootstraps.

| Signal | Pooled (any agent, any task) | Same agent and task |
|---|---|---|
| Waste rate v1, 7 datasets | 0.49–0.64 by dataset | **0.505 [0.494, 0.514]** |
| Waste rate v2, 7 datasets | | 0.515 [0.504, 0.526] (0.510 with run length partialled out) |
| M1 gradient boosting, 60 features, first 20 steps | 0.52–0.65 | 0.496 [0.487, 0.506] |
| M3 pairwise, trained for exactly this comparison | | 0.503 [0.493, 0.513] |
| M4 centred on sibling attempts | | 0.500 [0.490, 0.510] |
| S1–S4 sequence monitors, first 20 steps | 0.52–0.63 | 0.491–0.504 |
| M1, full run | | 0.567; 0.517 when only normally finished runs are kept |
| LLM judge, SWE-rebench, 20 steps (450 runs) | 0.617 [0.524, 0.708] | 0.523 [0.453, 0.593] |
| LLM judge, Terminal-Bench, 10 steps (360 runs) | 0.816 [0.740, 0.884] | 0.517 [0.433, 0.604] |

- **Positive control:** a planted within-group signal of 0.536 is recovered as 0.520 and one of
  0.577 as 0.568. The monitors can find a real signal.
- **The excess at full-run length is how the run ended** (timeouts, crashes). The harness already
  reports that.
- **Stop rules:** a waste-based stop rule's gain over a step cap is between-task; its within-task
  part is about 1 point and never significant. Skipping (agent, task) pairs predicted to fail
  before running saves 10–36% of compute at 1% loss, more than any stop rule (2–11%).

### 4.5 Where run-level signal does exist

Comparing a run with *solved and failed runs of the same task* beats a permutation null on 6 of 7
datasets, by +0.06 to +0.16 AUROC, but only at full-run length (≤ 0.04 at 10–20 steps).
References from other tasks carry nothing. A monitor on a new task, mid-run, has neither.

### 4.6 How the field evaluates

We screened 31 papers that evaluate run-level failure signals (`results/landscape/`):
- 21 evaluate pooled across tasks and agents;
- none reports waste per agent;
- the two positive within-(agent, task) results both use same-task references.

### 4.7 Released artefacts

`release/` contains:
- run-level waste labels for all 124,691 runs (v1 and v2, tokens where available);
- task-hashed 5-fold splits;
- `eval_within.py`, which scores any monitor at the four control levels with cluster-bootstrap
  intervals.

---

## 5. Using it on your own agent runs (customer tool)

The tool gives a waste report for any batch of agent runs: how many steps were wasted, which rule
flagged each one, and the share of tool output and model cost that went to them. It applies the
same v2 rules as the paper. A consistency check confirms it: 160 sampled real runs across four
log formats give exactly the pipeline's per-run counts (`scripts/check_analyze.py`).

### 5.1 Install

```bash
git clone https://github.com/akashgoyal/doomed-run-early-warning && cd doomed-run-early-warning
uv sync                       # or: pip install -e .
```

### 5.2 Command line

Sample inputs for every format, with expected outputs, are in `examples/` (see
`examples/README.md`). `uv run python tests/test_examples.py` checks that the tool reproduces them.

```bash
# a directory of trajectories (recursive); format is detected per file
uv run drw-waste path/to/runs/ --out waste_report

# your own logs in the generic JSONL format (one run per line)
uv run drw-waste my_runs.jsonl --out waste_report

# one HTML page per run: the input as read, the parsed steps, each finding linked to its evidence step
uv run drw-waste path/to/run.traj.json --html --out waste_report      # -> waste_report/html/<run>.html

# force a format, keep every step (not only wasted ones) in steps.csv
uv run drw-waste trajs/ --format mini --all-steps --out waste_report

# without installing the entry point
uv run python -m drw.analyze examples/generic_runs.jsonl --out waste_report
```

**Accepted formats:**

| `--format` | What it reads |
|---|---|
| `generic` | `{"run_id", "resolved"?, "steps": [{"cmd", "output", "exit_code"?, "timeout"?, "format_error"?, "kind"?}]}`, one per line in `.jsonl`, or `{"runs": [...]}` in `.json` |
| `mini` | mini-SWE-agent / SWE-agent `*.traj.json` |
| `atif` | Harbor / Terminal-Bench `trajectory.json`: Terminus keystrokes or tool calls. The outcome is read from the trial's `result.json` |
| `openhands` | OpenAI-style message list with tool calls (OpenHands) |

For another agent framework, convert each tool call to one generic step: the command or
tool-plus-arguments as `cmd`, the tool result as `output`. A rejected or unparseable call is
`{"cmd": null, "format_error": true}`.

**Example output** (real data: one SWE-bench Verified submission, 500 runs):

```
runs: 500   steps: 18619   wasted steps: 548 (2.9%)   runs with any waste: 294
share of tool output that came from wasted steps (mean over runs): 2.4%
by rule: format_error 5, exact_repeat 26, repeated_error 15, redundant_view 502, timeout 0
most wasteful runs (of those with >= 10 steps):
  django__django-13343: 4/17 steps (24%)
  django__django-14765: 3/13 steps (23%)
  scikit-learn__scikit-learn-12682: 13/65 steps (20%)
```

A Terminal-Bench harness (445 runs): 4.0% of steps wasted, mostly exact repeats. The waste rate
is 3.5% in resolved runs and 5.6% in unresolved runs.

**Files written to `--out`:**
- `runs.csv`: one row per run, with `n_steps`, `n_wasted`, `waste_rate`, `wasted_output_share`,
  `wasted_cost_share` (when the log has prompt sizes), `n_<rule>` per rule, `n_rerun_unchanged`
  and `resolved` (when known).
- `steps.csv`: every wasted step, with its run, index, kind, rule, exit code, output size,
  command, `evidence_steps` (the earlier step that makes it waste) and `why` (a one-line reason).
- `html/<run>.html` with `--html`: real examples are in `docs/examples/`.
- `summary.json`: batch totals, counts by rule, the resolved vs unresolved split, and any skipped
  or failed files.

### 5.3 Python API

```python
from drw.analyze import analyze_steps, analyze_file

rep = analyze_steps([
    {"cmd": "cat app.py", "output": open("app.py").read(), "exit_code": 0},
    {"cmd": "cat app.py", "output": open("app.py").read(), "exit_code": 0},   # flagged: exact_repeat
], run_id="demo")
rep["summary"]   # {'n_steps': 2, 'n_wasted': 1, 'waste_rate': 0.5, 'n_exact_repeat': 1, ...}
rep["steps"]     # per-step: kind, wasted, rule, cmd, ...

for r in analyze_file("runs/trial-1/agent/trajectory.json"):   # any supported format
    print(r["summary"]["run_id"], r["summary"]["waste_rate"])
```

Because the rules are causal, `analyze_steps` can be called on a growing prefix of a live run, for
example to show a live waste counter.

### 5.4 How to read the numbers (and what not to claim)

- **Compare configurations, not runs.** Waste rate is stable per agent configuration (split-half
  reliability 0.98) and responds to changing the model, scaffold or settings. Use it to
  A/B-test agent setups and to put a cost on waste.
- **Do not use a run's waste to predict that the run will fail,** or to kill runs early. Within
  the same agent and task this is at chance (Section 4.4). The resolved vs unresolved split in the
  report reflects which tasks were hard and which agents were weak.
- **The rates are lower bounds.** The rules have precision about 0.91 but recall about 0.3. They
  miss waste inside reasoning text, and wasted exploration that does not repeat itself.
- **`rerun_unchanged` is a hint, not waste.** It is counted separately: a re-run test is
  sometimes the right thing to do.
- **Cost share** is proportional to prompt size plus 4× output size per step, when the log
  records them (mini-SWE-agent, Terminal-Bench). Use the provider's billing for dollars; prompt
  caching lowers the cost of re-read context.

### 5.5 Benchmark reference points (v2 final)

These give a customer a reference for their own number:
- vendor CLIs 2.8%;
- Terminal-Bench harnesses 2.4–5.2%;
- OpenHands 4.4%;
- SWE-bench Verified 7.4%;
- SWE-rebench 8.8–10.6%.

The best configurations are below 1%, the weakest above 30%.

---

## 6. The paper: claim, contributions, status

**Claim.** Wasted effort belongs to the agent, not the run. Failure monitors that read run
behaviour mostly identify the agent and the task. They should be evaluated within (agent, task),
and engineering effort against waste belongs in the agent.

**Contributions.**
1. Causal, audited, action-level waste detectors applied to 124,691 runs: 8 datasets, 3 task
   families, 71+ configurations.
2. A variance decomposition on repeated-attempt data that separates agent, task and run, for both
   waste and pass/fail.
3. An agent-change quasi-experiment with placebo reruns.
4. A within-(agent, task) null for waste, learned monitors, sequence monitors and an LLM judge,
   with positive controls.
5. A map of where run-level signal does exist (same-task references, full run).
6. A landscape of how 31 papers evaluate, plus a release with an evaluator, so others can test
   monitors within (agent, task).

**Venue status** (`docs/venue_assessment.md`). We chose the main-track empirical framing (not a
position paper), and the main-track evidence is complete. Still open:
- **N4:** a human audit of the labels. It needs annotators.
- **N5:** done (2026-12-22), negative: detector-triggered notices did not cut tokens (ratio 1.03 [0.94, 1.13]) and raised flagged waste by 4.2 steps/run (results/exp1, results/exp1_sens).
- Re-scoring with the released StopLoss 7B monitor (N3): running on the office pod (docs/n3_stoploss_plan.md).

The industry-track version would lead with Section 5 (the tool) and Section 4.1 (cost).

---

## 7. Limitations

- **Labels:** all audit labels came from Claude, not humans. There was one full-run re-check
  (κ = 0.79) and one held-out sample.
- **Recall** is about 0.3. Prevalence and cost are lower bounds, and reasoning-text waste is not
  covered.
- **Parser coverage:** 13 of 76 Terminal-Bench submissions are parsed. Some CLIs log no outputs
  (Junie) or no rejected calls (Codex), so their waste undercounts.
- **Repeated attempts:** SWE-bench Verified has one attempt per (agent, task), so its run-level
  analyses rely on the other datasets.
- **Cost:** costs are character-based except on Terminal-Bench, and caching is ignored in the
  direct shares.
- **One live intervention, one model:** Experiment 1 (gpt-oss-20b, 12% resolve) is the only live
  test; the rest of the evidence is observational on frozen logs.

---

## 8. Where everything is

| Path | What |
|---|---|
| `README.md` | Step-by-step commands to reproduce every result and to run the tool |
| `src/drw/waste.py` | Waste rules v1 and v2 |
| `src/drw/analyze.py` | Customer tool (CLI `drw-waste`, Python API) |
| `src/drw/{parse,rebench,cli,tb2,tb2_tools,openhands}.py` | Log parsers |
| `scripts/` | Every build and analysis script (usage in each docstring) |
| `results/` | Every result file cited here |
| `release/` | Public run-level labels, splits, `eval_within.py` |
| `docs/REPORT.md` | Detailed analysis log |
| `docs/paper/draft.md` | Paper draft |
| `docs/related_work.md` | Literature check |
| `docs/decisions.md` | Dated decision log, including pre-specified designs |
| `docs/STATUS.md` | Current status and open items |
| `tests/test_analyze.py`, `scripts/check_analyze.py` | Tool tests (self-contained, and against the pipeline) |
