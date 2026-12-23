# Methods route: experiment plan (pre-registered 2026-12-16)

This plan is fixed before any live run. Changes after the pilot are allowed only where a rule
below says so, and each one is logged in `docs/decisions.md`.

## Question

Can cheap, detector-triggered interventions at inference time cut the cost of a coding agent's
wasted effort without lowering its resolve rate? Do they change its behaviour (fewer loops), not
just the size of its context?

Why this question, given the literature (`docs/related_work.md`):
- Failure *prediction* from waste is dead within task. Our own data and two concurrent papers show
  this, and our stop rule's gain is almost entirely between-task (`results/stop_decomposition.json`).
- Prior mitigation work has gaps:
  - AgentDiet and TraceLite trim context with an extra LLM call or a compressor and report token
    savings.
  - 2609.30725 tests skills and retrieval, and reports cost per task, but in a single run per task
    and without detector-triggered control.
  - None measures the effect on resolve rate with repeated attempts per task.

## Interventions (fixed; triggers = the audited detectors, thresholds unchanged)

Code: `src/drw/interventions.py` (`WasteAwareAgent`, `decide`). Only what the model *sees*
changes; commands always execute.

| Trigger (detector, audited precision) | What the model sees instead |
|---|---|
| exact_repeat (CLI 15/15, common scaffold 20/20) | A one-line pointer: same command, identical output, nothing changed since step k |
| redundant_view, per-file rule (93% of its extra flags were waste) | A one-line notice plus only the lines not shown since the file last changed |
| repeated_error (9/20 common scaffold, 3/15 CLI) | The output unchanged, plus a one-line "same error as step k; change something first" nudge |

Format errors are excluded, because mini-SWE-agent's default format-error message already shows a
worked example. Output overflow is excluded because it is not waste.

**Offline estimate** (`scripts/replay_interventions.py`, `results/intervention_replay.json`).
- Data: 4,619 recorded SWE-rebench runs on test tasks.
- Firing rates: the interventions would fire on 2.2% (repeat), 3.7% (re-read) and 0.2% (error)
  of steps.
- Context removed, if the agent otherwise behaved the same: 4.9% of input characters pooled; per
  config, median 3.3%, range 0.5–22.7%.
- The large values come from weaker models' runaway loops (Gemma 4 31B: 21% of steps are exact
  repeats). Any further saving has to come from changed behaviour, which only the live experiment
  can measure.

## Design

- **Tasks.** SWE-rebench Python `python_spring2026`: the 110 tasks of our observational analysis.
  The metadata and Docker images come from `nebius/SWE-rebench-leaderboard` and are all public.
- **Harness.** mini-SWE-agent 2.4.6, stock `swebench.yaml`: tool calls, step limit 250, 60 s per
  command. The cost limit is off (local model). Runner: `scripts/run_experiment.py`.
- **Scoring.** `src/drw/rebench_eval.py`, the SWE-bench pytest procedure on the task image. It is
  validated against published leaderboard outcomes (`results/rebench_eval_validation.json`). The
  gold patch resolves and an empty patch doesn't.
- **Model.**
  - Primary: gpt-oss-20b (MXFP4) on vLLM, reasoning effort medium, temperature 1.0.
  - **Switch rule:** if the control resolve rate in the pilot is below 15%, the primary model
    becomes Qwen3.6-35B-A3B. It is open, fits one GPU, and the leaderboard has it at 34% under a
    different scaffold. gpt-oss-20b then becomes secondary.
- **Arms.** `control` (flags logged, nothing changed) and `intervene` (all three interventions).
- **Runs.** 5 attempts per task per arm, so 110 × 5 × 2 = 1,100 runs. Arms are paired by (task,
  attempt) with the same sampling seed (common random numbers).
- **Pilot (discarded from the analysis).** 20 dev tasks × 2 attempts × 2 arms, to check the
  pipeline, apply the switch rule, and measure run time. No intervention is changed after the
  pilot unless it is broken (a crash, or a notice that misreports). Any fix is logged.

## Outcomes and analysis (fixed)

All differences are intervene minus control, paired by task, with 95% task-cluster bootstrap CIs
(2,000 replicates, seed 0).

1. **Primary, cost.** Total tokens per run (prompt + completion, as reported by vLLM), as a ratio
   of means. Claim a saving if the upper CI bound is below 1.
2. **Primary, safety.** Resolve rate. Non-inferiority margin: 4 points. Claim it if the lower CI
   bound of the difference is above −4. The power analysis follows the table.
3. **Secondary.**
   - Steps per run.
   - Detector-flagged waste per run, using true outputs.
   - Behaviour after a trigger: the share of interventions followed by the same waste type within
     the next 3 steps, compared with control steps where the trigger would have fired.
   - Share of runs ending in step-limit or repeated-format exits.
   - pass@5.
4. **Heterogeneity (exploratory).** The effect by control waste tercile of the task, to check
   whether savings concentrate in loop-prone runs.

**Power** (from per-task resolve rates of open models in our data, 110 tasks, 5 runs per arm,
paired):

| Model in our data | Resolve rate | SE of difference | 80%-power non-inferiority margin |
|---|---|---|---|
| Qwen3.6-35B-A3B | 0.34 | 1.6 points | 4.1 points |
| Gemma 4 31B | 0.17 | 1.6 points | 3.9 points |

For cost, the within-task SD of log(steps) of about 0.25 gives an SE of the mean log difference
of about 0.015–0.03. A 5% token saving is therefore detectable.

## Experiment 2 (after Experiment 1): keep state on restart vs continue

**Dropped 2026-12-23** (docs/decisions.md, docs/novelty_plan.md): 2610.35971 already answers it; the branching experiment E3 replaces it.

This answers 2610.35971, where continuing a run beat cold restarts. The policy:
- When the online tracker sees a run of consecutive wasted steps (threshold fixed on dev tasks
  from control runs of Experiment 1), restart the attempt.
- The restart keeps the repository diff and a summary of the failed tests.
- It is compared with continuing at matched total tokens.

The design will be fixed and logged before it runs.

## What it needs (not available in this container)

- **One GPU with ≥40 GB** (H100 or A100 80 GB recommended) for vLLM, plus Docker on the same
  machine.
- **Disk.** Task images are about 4.5–5.5 GB each. Use `--prune-images` to keep one per worker,
  which needs about 60 GB free for 8 workers.
- **A Docker Hub login** (`docker login`). Anonymous pulls hit "429 Too Many Requests" after a few
  images in this container.
- **Time (rough guess, not measured).** At 50–100 model calls per run with 8–16 parallel agents,
  1,100 runs take about 2–4 days on one H100. The pilot (80 runs) takes a few hours. The pilot
  will measure this properly.
