# Office handoff: Experiment 1 on the office pod

For Claude Code on the office machine or pod. The project's main work happens in a cloud session
that cannot see the pod; the pod cannot push to GitHub. So results come back as **text the user
pastes** (results/exp1/summary.md is made for that) or a zip the user carries. Keep everything you
want the main session to see in that summary or in a short note the user can paste.

## What is running

- **Experiment 1** (pre-registered in docs/methods_plan.md, changes in docs/decisions.md): waste
  interventions vs control. SWE-rebench Python tasks, mini-SWE-agent 2.4.6 (tool calls, step limit
  250), gpt-oss-20b on llama.cpp. 99 tasks passed the gold check x 2 arms x 5 runs = 990 jobs.
  Arms are paired by (task, run) with the same seed.
- **Pod:** 8 x T4, no Docker (tasks run in udocker), no registry access; images and the llama-server
  binary come from this repository's GitHub releases. Everything is driven by `bash office/start.sh`
  (subcommands: `check`, `images`, `selftest`, `start`, `status`, `stop`). Settings: office/config.env.
  Four llama-servers on ports 8000-8003 (two GPUs each, 3 slots each); runner 8 tasks x 2 jobs.
- **Outputs:** `runs/exp1/` (results.jsonl, trajs/, infra_errors.jsonl, runner.log, run_config.json,
  run_history.jsonl, snapshots/, results.removed.jsonl, trajs_removed/). Log: runs/office/start.log.
  Pilot: runs/pilot (not analysed). Gold check: runs/gold_check.

## Rules for this pod

- **Do not change process code** (scripts/run_experiment.py, src/drw/*, office/start.sh) while the
  run is going or between restarts, unless the user asks. Config changes in office/config.env only
  with the user's agreement. If you find a bug, describe it (file, line, evidence) for the user to
  pass on; do not fix it on the pod.
- Do not delete anything under runs/. `bash office/start.sh stop` drains (finishes running jobs);
  `start` resumes and skips finished jobs.
- Do not edit scripts/analyze_experiment.py to change what is computed: it is the pre-registered
  analysis. If it crashes, report the traceback; a minimal fix that does not change any number
  (e.g. a pandas version issue) is fine, but say exactly what you changed.

## Checking progress

```bash
bash office/start.sh status                       # servers, GPUs, runner, progress, ETA
wc -l runs/exp1/results.jsonl                     # finished jobs (990 when done)
tail -n 30 runs/exp1/runner.log
grep -c . runs/exp1/infra_errors.jsonl            # attempts thrown away as server/sandbox failures
```

Expected: all 8 GPUs busy, about 30-40 jobs/hour. Server parse errors from llama.cpp ("does not
match the expected peg-native format") are now format errors inside the run (field
n_server_parse_errors), not infra errors; new infra errors with that text would mean the fix is not
active (check `git log -1` on the pod and that the runner was restarted after the pull).

## Analysing (when results.jsonl has 990 rows, or for an interim look the user asks for)

```bash
.venv/bin/python scripts/analyze_experiment.py runs/exp1 results/exp1
cat results/exp1/summary.md
```

Use `.venv/bin/python` (made by start.sh with the pinned packages), not `uv run`: uv may try to
reach pypi.org, which the pod blocks. It reads only files; it is safe while the runner is going. To
analyse a downloaded copy elsewhere, any Python with pandas, numpy and scipy works:
`python scripts/analyze_experiment.py <path>/runs/exp1 <out>`. A self-test:
`.venv/bin/python -m pytest -q tests/test_analyze_experiment.py` (needs pytest).

Interim looks are for checking the pipeline only; say clearly in anything you write that they are
interim and not the result. Then give the user **results/exp1/summary.md verbatim** to paste back,
plus anything odd you noticed (see checks below). Do not write conclusions into the paper or docs.

### How to read the output

- **Primary cost:** token ratio intervene/control (mean tokens per run, paired by task). A saving is
  claimed only if the upper CI bound is below 1.
- **Primary safety:** resolve-rate difference; non-inferior only if the lower CI bound is above -4
  points. Both primaries are judged on the CI, not the point estimate.
- **Secondary:** steps, wasted steps (detector flags on the true outputs), interventions, step-limit
  and repeated-format exits, pass@k, behaviour after a trigger (share of trigger steps followed by
  the same waste within 3 steps; control events are steps with the trigger's flag, a superset for
  redundant_view). Heterogeneity by control-waste tercile is exploratory.
- **Parse-error rule:** rows recorded before 2026-12-21 have no `parse_policy` (old rule: resampled
  silently, then the run was dropped as an infra error). Every task has a single rule. The summary
  repeats the primaries per rule and tests whether parse errors (new) or dropped attempts (old) differ
  between arms (two-sided binomial).
- CIs are task-cluster bootstrap, 2,000 replicates, seed 0. Results are reproducible exactly.

### Sanity checks to report

- jobs per task should be 10 for every task (summary line "jobs per task"); duplicates 0.
- rows with 0 tokens should be 0 (a token count of 0 means usage was not reported).
- trajectories missing should be 0.
- Exit statuses: mostly Submitted; many `Error` rows mean something broke (look at the `error`
  field of a few and report).
- Interventions per run in control must be 0.

### Result fields (results.jsonl, one row per job)

task, arm, run, seed (same for both arms of a pair), resolved (main outcome), f2p (target tests
passed/total), exit_status, error ("empty submission" = nothing submitted), n_calls (all model calls
incl. unusable replies; the step limit counts these), n_steps (commands run), n_wasted (steps with a
waste flag, excluding ones flagged only redundant_view_pf), n_intervened (0 in control),
prompt_tokens, completion_tokens, true_obs_chars / shown_obs_chars (output size vs what the model
saw), wall_s, api_base, finished_at, parse_policy and n_server_parse_errors (new rows only).
infra_errors.jsonl has the same fields but its rows are discarded attempts, not results.

## Sensitivity rerun (step 8 of start.sh, after Experiment 1)

`bash office/start.sh start` runs the pre-specified rerun of the 26 old-rule tasks into
runs/exp1_sens (260 jobs) and then `scripts/analyze_sensitivity.py`, which writes
results/exp1_sens/summary.md: give that to the user verbatim, as for Experiment 1.

## N3: StopLoss re-score (after Experiment 1; docs/n3_stoploss_plan.md)

`bash office/start.sh n3` (background; progress: `bash office/start.sh n3-status`, log
runs/office/n3.log). It downloads release n3-stoploss-v1 (~8.5 GB) into runs/n3/model, stops the
gpt-oss servers, starts 8 StopLoss servers (ports 8100-8107, one per GPU), scores every window into
runs/n3/scores.jsonl (resumable: rerun the same command after any interruption), checks the adapter
on 500 windows, and writes results/n3/summary.md. Give that file to the user verbatim. The repository is private: the download uses the login git uses for `git pull` (or GITHUB_TOKEN in office/secrets.env); "N3 download failed" with a 404 means no token with read access was found. Sanity
checks in its first line: missing 0, token_count_mismatch 0, readout_outside_top near 0, p3 close
to 1, and the LoRA check mean_abs_diff clearly above 0.

## N3 positive control (run right after N3, while its servers are up)

`bash office/start.sh n3-control` (a few minutes; foreground) scores 4,157 of StopLoss's own
training windows and writes results/n3_control/summary.md. Give that file to the user verbatim.

## Campaigns after N3 (docs/novelty_plan.md)

Each is one command, runs in the background, resumes with the same command, and stops the other
model servers first (one model on the GPUs at a time):

| Order | Command | What | Results |
|---|---|---|---|
| 1 | `bash office/start.sh start exp1b` | Experiment 1 with gpt-oss-120b (pilot, then 99 tasks x 5 x 2) | results/exp1b/summary.md |
| 2 | (E3 branching: command added when its code is ready) | | |
| 3 | `bash office/start.sh start e4_20b_low`, then `e4_20b_high` | gpt-oss-20b at low / high effort, control only | runs/e4_20b_*/results.jsonl |
| 4 | `bash office/start.sh start e4_gemma` | Gemma, control only, after a pilot gate | runs/e4_gemma/results.jsonl |

`bash office/start.sh status` (shows the running campaign), `logs`, `stop` work as before. If a
pilot gate stops a campaign, report the line in runs/office/state/<name>/pilot_gate.txt; do not
change the gate. If the 120b server does not fit, set LLAMA_PARALLEL=4 in
office/campaigns/exp1b.env and rerun (a serving setting, not part of the design).

## What comes next (planned in the main session, not to be started here without the user)

1. Main session analyses Experiment 1 from the pasted summary / zip.
2. N3 (above).
3. Experiment 2: restart with kept state vs continue (docs/methods_plan.md), design fixed first.
