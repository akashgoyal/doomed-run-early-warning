# Beyond the concurrent within-task nulls: plan (fixed 2026-12-23, before any of these runs)

Changes after this date go to docs/decisions.md. Models: only those on the office pod (8 x T4):
gpt-oss-20b, gpt-oss-120b and Gemma.

## The weakness

Three concurrent papers already report that run-level failure signals are near chance within a
task:
- 2610.05572: behaviour features, released monitors and hidden-state probes at 0.50-0.55 within
  task; abort-only stopping pays only at within-task AUROC of about 0.84-0.93.
- 2610.35971: within-task AUC 0.50; restart gains are between-task; continuing beats restarting
  in 216 of 224 configurations.
- 2611.08285: failure predictors mostly reproduce issue difficulty and model ability.

A reviewer can say our run-level null repeats theirs. What they leave open, and what we add:

| Open question after the concurrent work | Their evidence | What we add |
|---|---|---|
| Would a *better* monitor work? | Particular monitors fail | **E3:** the ceiling for *any* monitor that sees the run so far, measured by branching runs |
| Why do monitors fail? | Not addressed | Waste is an agent trait (Section 4.1), and E3 asks whether the outcome is decided by step k |
| Is the agent effect causal or a leaderboard artefact? | Observational | **E4:** agents *assigned* by us on identical infrastructure, seeds and tasks |
| Does acting on run-level waste help? | Restart policies (offline replay) | **E1 + E1b:** live, pre-registered interventions on two agents |

## E1b: Experiment 1 replicated with gpt-oss-120b

- **Design:** identical to Experiment 1 (docs/methods_plan.md): mini-SWE-agent 2.4.6, stock
  SWE-bench configuration, the 99 tasks that passed the gold check, 5 attempts x 2 arms with the
  same seeds per (task, attempt), temperature 1.0, default (medium) reasoning effort, llama.cpp
  b13546. A server's reply that it cannot parse is an in-run format error from the start (the rule
  Experiment 1 ended with). The only change is the model.
- **Pilot:** 20 dev tasks x 2 x 2, discarded. It checks the pipeline, records the control resolve
  rate, and measures run time. No model switch: the purpose is a second agent.
- **Run-time rule (outcome-blind):** if the pilot's wall time projects the main run at more than
  6 days, the main run uses 3 attempts per arm (594 runs) instead of 5. This is decided from wall
  time only, before any main-run outcome.
- **Serving:** one server on all 8 GPUs (the weights are ~61 GB). The layout is a serving choice
  and does not change the design.
- **Analysis:** scripts/analyze_experiment.py unchanged -> results/exp1b. Added comparison: the
  difference in log token ratio and in resolve difference between the two models, with a
  task-cluster bootstrap over the 99 common tasks. The intervention effect is called
  agent-dependent if the 95% interval of the difference in log token ratio excludes 0.
- **Prediction:** no token saving with 120b either (upper bound >= 1).

## E3: how much of a run's fate is decided by step k? (branching)

The concurrent papers show particular monitors fail. E3 measures what *any* monitor could achieve.

- **Sources:** control-arm runs of Experiment 1 (gpt-oss-20b) and E1b (gpt-oss-120b). We use
  "mixed" (model, task) groups: at least one of the 5 control attempts resolved and at least one
  failed.
- **Branch points:** after k = 5, 20 and 40 model calls, for runs that are still running at k.
- **Branches:** M = 4 per (run, k). Each starts from the run's own state at k, with a new seed
  derived from (task, attempt, k, branch), disjoint from the main seeds.
- **State at k:** a fresh sandbox from the task image, where the run's first k calls' actions are
  re-executed in order. mini-SWE-agent runs each command in a fresh shell, so the state is the
  filesystem. A prefix is *faithful* if every replayed command gives the recorded exit code and
  the recorded output, after masking digit runs, hex strings of 7+ characters and temporary
  paths. The main analysis uses faithful prefixes; a sensitivity analysis uses all of them.
- **Continuation:** the control agent with the recorded messages of the first k calls verbatim,
  its call counter at k and the same step limit of 250, then the usual scoring.
- **Budget:** at most 1,600 branch jobs per model. If there are more, groups are sampled at
  random (seed 0).

**Outcomes, per model and k:**
1. **Fate share F_k:** the share of within-(model, task) outcome variance explained by the
   prefix. It is the variance between prefixes of p(success | prefix) over p(1 - p), estimated by
   moments with a binomial correction, pooled over groups, with a task-cluster bootstrap CI.
2. **Oracle monitor AUROC A*_k:** within-(model, task) AUROC of a prefix's branch success rate
   for the original run's outcome. The branches are independent draws from the same prefix, so
   this estimates what a monitor that knew p(success | prefix) could reach. M = 4 makes it
   conservative, so we also report the value implied by F_k under a beta-binomial fit.
3. **Monitors on the same prefixes:** the waste rate, M1 (Section 4.4b) and StopLoss (if N3
   shows it transfers), against A*_k.
4. **Waste already incurred:** within (model, task), a logistic regression of branch success on
   the prefix's flagged-waste count at k, clustered by task. It asks whether waste so far lowers
   this run's future success when agent and task are fixed.

**Predictions:** F_5 < 0.1, A*_5 < 0.6, and F_k rises with k. The waste coefficient is near 0.

**Readings, fixed in advance:**
- If A*_k <= 0.6 at k = 5 and 20, early in a run the outcome is mostly not decided yet. Then no
  monitor can do well within (agent, task) for these agents, and abort-only stopping cannot reach
  the 0.84-0.93 that 2610.05572 says it needs.
- If A*_k >= 0.7 while the monitors sit near 0.5, the information is in the prefix and monitors
  miss it. This reverses our reading toward "monitors could work"; it is reported prominently.
- In between, the gap between A*_k and the monitors is the room left for a better monitor.

**Implementation details fixed 2026-12-24, before any branch runs** (docs/decisions.md):
- k counts model calls as mini-SWE-agent does (a call that ended in a format error is a call).
  A recorded format-error call is replayed as the same format error, so the consecutive-error
  counter carries over (three in a row still ends the run).
- Replay: each recorded command runs in the fresh sandbox; the history the model sees holds the
  recorded observations verbatim; fidelity compares return code and masked raw output per command
  (src/drw/branching.py). A prefix is faithful if all its branches' replays are.
- Run-time rule (outcome-blind): groups are taken in a random order (seed 0) while the projected
  time fits MAX_DAYS (20b: 3 days at 12 jobs at a time; 120b: 4 days at 6), projected from the
  source runs' seconds per call x calls after k. The cap of 1,600 jobs still applies.
- Monitors on the same prefixes: the waste rate now; M1 once its feature extractor is ported to
  live trajectories (reported when done, not a condition for the rest); StopLoss is not run (N3:
  no transfer, so the plan's condition is not met).
- Code: scripts/e3_plan.py, scripts/run_branches.py, scripts/analyze_e3.py; campaigns e3_20b,
  e3_120b. Tests: tests/test_branching.py, tests/test_analyze_e3.py.

**Result e3_20b (2026-12-26):** reversal case under the fixed reading (strict A*_20 = 0.741, waste
monitor 0.50); see results/e3_20b/README.md.

**Post-hoc addition 2026-12-24 (after the first e3_20b status, before any branch outcome was read):**
about half the replays were strictly unfaithful, all with the same return codes and nearly all in
`grep -R ... | head` or `find`, whose output order depends on the disk (source runs recorded on
pod 1, branches on pod 2). A prefix is faithful in all its branches or in none. Added:
- a third row set, **state-faithful (post hoc)**: a prefix also counts if every replay mismatch is
  in a read-only command (drw.branching.read_only: grep, find, ls, cat, `sed -n`, ...; any redirect
  to a file, tee, `-i`, heredoc, pytest or python counts as a write);
- every mismatch is recorded (mismatch_list), and scripts/e3_replay_check.py replays prefixes left
  unknown by older rows once without a model (plus an agreement check on known prefixes);
- scripts/e3_fidelity.py for the diagnostics.
The main analysis and its fixed reading stay on the strict rows; analyze_e3 reports strict,
state-faithful and all prefixes side by side.

## E4: agents assigned on identical infrastructure

Leaderboard agents differ in submission date, provider, hardware and harness version. E4 holds
all of that fixed and changes only the agent.

- **Cells (control arm only, 99 tasks x 5 attempts, same seeds and scaffold):**
  - gpt-oss-20b at medium effort: Experiment 1's control arm.
  - gpt-oss-120b at medium effort: E1b's control arm.
  - gpt-oss-20b at low effort and at high effort: new, set with llama.cpp's `--reasoning-effort`.
  - Gemma: Gemma 4 31B (instruction-tuned) if the pod has it, else the largest
    instruction-tuned Gemma there. Converted to GGUF Q8_0 (T4 has no bf16; the converter writes
    Q8_0 directly).
- **Gemma gate (pilot, 20 dev tasks x 2, control only):** proceed if control resolve is at least
  5% and at most 30% of runs end in repeated format errors. Otherwise the Gemma cell is dropped
  and reported as such.
- **Analysis:**
  - Variance decomposition of rank-transformed waste and of pass/fail into agent, task,
    agent x task and run, with the Section 4.1 code.
  - Effort contrasts (20b low -> medium -> high) on waste and resolve, task-paired bootstrap.
  - If the Gemma is Gemma 4 31B, which is on the SWE-rebench leaderboard (547 runs), compare its
    waste rate and its rank among agents under our infrastructure with the leaderboard's.
- **Predictions:** agent share > task share for waste, and the reverse for pass/fail; effort moves
  waste by less than the model change does.

## Dropped: Experiment 2 (restart vs continue)

2610.35971 already shows that continuing beats restarting in 216 of 224 configurations. E3
answers the more basic question (is the outcome decided early?) with the same GPU time.

## Order on the pod and rough time

1. N3 (running).
2. E1b: pilot, then the main run. Days; the pilot measures how long.
3. E3 on gpt-oss-120b (servers already up), then E3 on gpt-oss-20b. About 1-2 days each.
4. E4: 20b low, 20b high, Gemma. About 1 day each.

If time runs short before the deadline, E4's 20b-high and Gemma cells are cut first. E3 is not
cut.

## Paper changes (no GPU)

- A section setting our results against the three concurrent papers point by point.
- Reproduce their headline quantities on our data where they apply: the difficulty oracle's
  pooled vs within-task AUROC, and the within/between split of restart gains.
