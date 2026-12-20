# Wasted effort in LLM agent runs

How much effort do LLM coding agents waste? Who causes it: the agent, the task or the run? And
does waste in a run predict that the run will fail?

This repository contains:
- the waste detectors;
- the analysis of 124,691 public trajectories (8 datasets, 3 task families);
- the paper material;
- a **tool that reports waste in your own agent runs**.

**Start with [`docs/BRIEF.md`](docs/BRIEF.md).** It summarizes the project: existing approaches,
what was done, results with benchmark details, and how to use the tool.

Headline results:
- About 7.8% of tokens go directly to wasted actions.
- Waste is a trait of the agent configuration: the agent explains 0.18–0.75 of its variance, the
  task 0.01–0.06.
- Within the same agent and task, a run's waste does not predict failure (AUROC 0.505). Learned
  monitors and an LLM judge do no better.

---

## 1. Setup

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/). CPU only; 4 cores and 16 GB RAM are enough.

```bash
git clone https://github.com/akashgoyal/doomed-run-early-warning
cd doomed-run-early-warning
uv sync                                   # pinned dependencies from uv.lock
uv run python tests/test_analyze.py       # quick self-check, no data needed
```

## 2. Analyse your own agent runs (no downloads needed)

[`examples/`](examples/README.md) has one real sample per input format: SWE-bench (mini-SWE-agent),
Terminal-Bench (Harbor, with tool calls and with Terminus keystrokes) and OpenHands, plus
hand-written generic files. Their expected outputs are in `examples/expected/`. Try them all at
once with `uv run drw-waste examples --html --out /tmp/waste_report`, and check against the
committed outputs with `uv run python tests/test_examples.py`.

```bash
# bundled example (generic JSONL: one run per line)
uv run drw-waste examples/generic_runs.jsonl --out waste_report

# a directory of trajectories, searched recursively; format auto-detected per file:
#   mini-SWE-agent *.traj.json, Harbor/Terminal-Bench trajectory.json, OpenHands messages, generic JSON/JSONL
uv run drw-waste path/to/runs/ --out waste_report

# options
uv run drw-waste runs/ --format generic|mini|atif|openhands   # force a format
uv run drw-waste runs/ --all-steps                            # write every step to steps.csv, not only wasted ones
uv run drw-waste run.traj.json --html                         # also an HTML page per run: input, parsed steps, findings
uv run python -m drw.analyze runs/                            # same tool without the entry point
```

Output in `waste_report/`:
- `runs.csv`: per run, the steps, wasted steps, waste rate, wasted share of output and of cost,
  and counts by rule;
- `steps.csv`: each wasted step, with its rule and command;
- `summary.json`: batch totals.

Each wasted step in `steps.csv` also has `evidence_steps` (the earlier step(s) that make it waste) and
`why` (a one-line explanation). Example HTML reports on real benchmark runs, made with
`uv run python scripts/render_examples.py`:
[`docs/examples/swebench_django-13343.html`](docs/examples/swebench_django-13343.html) and
[`docs/examples/terminalbench_largest-eigenval.html`](docs/examples/terminalbench_largest-eigenval.html).

**Generic format** (one JSON object per line):

```json
{"run_id": "r1", "resolved": false,
 "steps": [{"cmd": "cat app.py", "output": "...", "exit_code": 0},
           {"cmd": null, "format_error": true},
           {"cmd": "pytest -q", "output": "...", "exit_code": 1, "timeout": false}]}
```

**Python:**

```python
from drw.analyze import analyze_steps, analyze_file
analyze_steps([{"cmd": "ls", "output": "a b"}, {"cmd": "ls", "output": "a b"}])["summary"]["waste_rate"]  # 0.5
[r["summary"] for r in analyze_file("trial/agent/trajectory.json")]
```

Use waste rate to compare agent configurations and to cost waste. Do not use it to predict that a
single run will fail (see `docs/BRIEF.md` §5.4). The rules have precision 0.91 and recall about
0.3, so the rates are lower bounds.

## 3. Reproduce the experiments

Each step below writes into `data/` (derived tables, not committed) or `results/` (committed).
All seeds are fixed and every source is pinned to a commit. Steps 3.1–3.3 download about 37 GB in
total. You can skip any dataset you don't need; the analyses in 3.4 then use the ones present.

### 3.1 Download raw trajectories

```bash
# (a) SWE-bench Verified, mini-SWE-agent submissions (~30 GB from the public S3 bucket)
git clone https://github.com/SWE-bench/experiments /tmp/experiments
git -C /tmp/experiments checkout $(cat data/experiments_commit.txt)
uv run python scripts/download.py /tmp/experiments data/raw
uv run python scripts/download.py /tmp/experiments data/raw --extra     # repeat runs of some models

# (b) SWE-rebench leaderboard: Python + multilingual, common scaffold + vendor CLIs (~620 MB)
bash scripts/download_rebench.sh data/raw_rebench

# (c) Terminal-Bench 2.0: Terminus-2 (~0.8 GB), then 11 other harnesses (~3.6 GB)
uv run python scripts/download_tb2.py
uv run python scripts/download_tb2.py "Terminus-KIRA__*" "Meta-Harness__*" "ClaudeCode__*" "WozCode__*" \
  "Gemini_CLI__Gemini-3.1-Pro-Preview" "Judy__*" "NexAU-AHE__*" "Simple-Codex__*" "Wecode__*" "Deep-Agents__*" "vix__*"

# (d) Nebius OpenHands corpus (~2 GB parquet, CC BY 4.0)
uv run python -c "from huggingface_hub import snapshot_download as d; d('nebius/SWE-rebench-openhands-trajectories', repo_type='dataset', revision=open('data/openhands_commit.txt').read().strip(), local_dir='data/raw_openhands')"
```

### 3.2 Parse and label every run (v1 rules)

```bash
uv run python scripts/build_dataset.py   data/raw          data          # SWE-bench Verified -> data/runs.parquet, steps.parquet
uv run python scripts/build_rebench.py   data/raw_rebench  data          # SWE-rebench Python
uv run python scripts/build_rebench.py   data/raw_rebench  data ml       # SWE-rebench multilingual
uv run python scripts/build_cli.py       data/raw_rebench  data          # vendor CLIs, Python
uv run python scripts/build_cli.py       data/raw_rebench  data ml       # vendor CLIs, multilingual
uv run python scripts/build_tb2.py       data/raw_tb2      data          # Terminal-Bench, Terminus-2
uv run python scripts/build_tb2.py       data/raw_tb2      data harness  # Terminal-Bench, other harnesses
uv run python scripts/build_openhands.py data/raw_openhands data         # OpenHands corpus
```

### 3.3 Detector variants and token counts

```bash
uv run python scripts/build_redundancy_pf.py data/raw data/raw_rebench data    # per-file redundancy -> data/*_pf.parquet
uv run python scripts/build_v2_counts.py /tmp/v2_scratch                       # v2 rules on all 8 datasets -> data/*_v2.parquet
uv run python scripts/wasted_tokens.py data results                            # tokens -> results/wasted_tokens.json
```

### 3.4 Analyses (paper results)

```bash
# prevalence, cost, whole-run and early-warning AUROC, stop rules (per dataset)
uv run python scripts/analyze.py data results                                   # SWE-bench Verified
uv run python scripts/stop_rule_bootstrap.py data results
uv run python scripts/analyze_swebench_repeats.py data results
for t in rebench rebench_ml cli cli_ml; do
  uv run python scripts/analyze_rebench.py data results $t
  uv run python scripts/rebench_stop_bootstrap.py data results $t
done
for t in tb2 tb2h oh; do
  uv run python scripts/analyze_rebench.py data results/$t $t
  uv run python scripts/rebench_stop_bootstrap.py data results/$t $t
  [ $t != oh ] && uv run python scripts/stop_decomposition.py data results/$t $t
done
uv run python scripts/stop_decomposition.py data results                        # between- vs within-task stop gain (SWE-rebench, CLIs)

# waste belongs to the agent: variance components, difficulty, agent changes, placebo
uv run python scripts/agent_level.py       data results     # -> results/agent_level/variance_components.json
uv run python scripts/agent_experiments.py data results     # agent-change pairs, v2 variance components
uv run python scripts/latent_passfail.py   data results     # pass/fail on the logit scale (GLMM)
uv run python scripts/difficulty_v2.py     data results
uv run python scripts/agent_changes_v2.py  data results

# the run-level remainder: control levels and pooled null
uv run python scripts/control_levels.py    data results     # AUROC at 4 control levels, all datasets
uv run python scripts/run_level_null.py    data results     # pooled within-(agent, task) AUROC + CIs
uv run python scripts/recall_ceiling.py    data results     # how much a recall gap could hide
uv run python scripts/reference_signal.py  data results     # same-task reference signal (~4 min)

# learned monitors (sklearn; pre-specified in docs/decisions.md)
uv run python scripts/learned_monitor.py             data results   # M1-M4 -> results/learned_monitor/summary.json
uv run python scripts/learned_monitor_fullrun_diag.py data results  # what drives the full-run excess
uv run python scripts/learned_monitor_power.py       data results   # positive control (planted signal)
uv run python scripts/sequence_monitor.py            data results   # S1-S4 order-aware monitors

# LLM judge. Packets are committed. Labels came from Claude subagents following
# results/llm_judge*/INSTRUCTIONS.md and are committed in results/llm_judge*/labels/
uv run python scripts/build_llm_judge.py     data results/llm_judge       # SWE-rebench packets (rebuild)
uv run python scripts/score_llm_judge.py     data results                 # -> results/llm_judge/scores.json
uv run python scripts/build_llm_judge_tb2.py data results/llm_judge_tb2   # Terminal-Bench packets (rebuild)
uv run python scripts/score_llm_judge_tb2.py data results                 # -> results/llm_judge_tb2/scores.json

# extras: context ceilings, divergence and attempt diversity; detector sensitivity
uv run python scripts/trajectory_extras.py data results
uv run python scripts/waste_sensitivity.py
```

### 3.5 Detector validation (label audits)

The labels are committed. These commands rebuild the samples and re-score them:

```bash
uv run python scripts/audit_detectors.py data/raw results 1000                              # output-overlap audit
uv run python scripts/sample_for_labelling.py data/raw data/raw_rebench results/labelling    # first audit sample
uv run python scripts/score_labels.py
uv run python scripts/sample_cli_labelling.py data/raw data/raw_rebench results/labelling_cli
uv run python scripts/score_cli_labels.py
uv run python scripts/score_label_recheck.py                                                # full-run re-check
uv run python scripts/score_v2_labels.py                                                    # held-out v2 audit -> results/labelling_v2/scores.json
```

### 3.6 Literature landscape

```bash
uv run python scripts/landscape_search.py results/landscape/queries.txt results/landscape/seen.json
uv run python scripts/landscape_fetch_abstracts.py results/landscape/seen.json
uv run python scripts/landscape_screen.py results/landscape        # manual screen: results/landscape/included.txt
```

### 3.7 Release and tool checks

```bash
uv run python scripts/build_release.py data release                # release/runs_labels.parquet, splits, MANIFEST
cd release && uv run python eval_within.py my_scores.csv --labels runs_labels.parquet && cd ..
    # score any monitor (columns: dataset, trajectory_id, score) at 4 control levels
uv run python scripts/check_analyze.py                             # customer tool == pipeline labels on real runs
```

### 3.8 Not runnable on CPU

- The live intervention experiment and the StopLoss monitor re-scoring need a GPU:
  `docs/gpu_runbook.md`, `scripts/run_experiment.py`.
- `scripts/validate_rebench_eval.py` needs Docker.

## 4. Hosting gpt-oss-20b on office GPUs (12 GPUs, no internet during the run)

**Shortcut: one command.** `office/` runs all of the steps below in order (setup, checks, servers,
gold check, pilot, main run with monitors, analysis), resumes after any stop, and is configured in
`office/config.env`: `bash office/start.sh check`, then `bash office/start.sh`. With internet on the
machine it sets itself up; without, it loads an offline bundle. Without Docker (a pod), tasks run
through udocker, which needs no daemon and no root. See `office/README.md`. The steps below are what it does.

The intervention experiment (N5) runs gpt-oss-20b on local GPUs: one model server per GPU group, and
a runner that sends the 1,100 agent runs to them. Everything is downloaded beforehand. Background
and design notes: `docs/gpu_runbook.md`.

**What is in place**

| Concern | How it is handled |
|---|---|
| Caching | Prefix caching on every server (vLLM `--enable-prefix-caching`; llama.cpp caches per slot). Each task is pinned to one server for all its jobs, so its prompt stays in that server's cache. Answers and test results are never cached: each attempt is a fresh sample in a fresh container. |
| Concurrency | `--workers` tasks at once, `--jobs-per-task` jobs of a task at once. New tasks go to the least loaded healthy server. |
| Thread safety | Results are appended under one lock, with flush + fsync. Trajectory files and container names are unique per job. Router and image cache are locked. A lock file (`<out>/.runner.lock`) stops a second runner on the same output folder. |
| Crash and resume | Rerun the same command. Finished jobs are skipped; jobs in progress rerun with the same seed; a half-written last line is ignored; leftover containers are removed. Every start is recorded in `<out>/run_history.jsonl`. |
| Server failures | A failed model call is an infrastructure error: logged to `infra_errors.jsonl`, never counted as a run. The server is benched for 10 min (`--bench-s`) and the task moves to another server. After 4 failures on every server the runner stops cleanly. |
| Stopping | Ctrl-C (or `kill`) once: no new jobs start, running jobs finish and are recorded. Twice: quit at once (those jobs rerun on resume). |
| Logging | `<out>/runner.log` (timestamped: start, each job, errors, moves), `<out>/router.json` (server load and benching), `runs/servers/server_<port>.log`. |
| Result backups | `results.jsonl` is copied to `<out>/snapshots/` every 30 min (`--snapshot-min`, last 48 kept). |
| Monitoring | `monitor_experiment.py` (progress, stuck jobs, integrity, per-server outliers) and `monitor_gpus.py` (idle GPUs, dead or stalled servers, wrong answers; optional automatic restart). |

**Steps**

```bash
# 1. On a machine WITH internet (Linux x86_64 + Docker, ~350 GB free): build the bundle
git clone https://github.com/akashgoyal/doomed-run-early-warning && cd doomed-run-early-warning
REVISION=<gpt-oss-20b HF commit> VLLM_VERSION=<pinned> ENGINE=both \
  bash scripts/offline_bundle.sh make /big/disk/drw_bundle          # ~85 GB; copy it to the office machine

# 2. On the office machine: probe, verify, load
bash scripts/probe_machine.sh > probe.txt                           # GPUs, CPU, disk, Docker
git clone /data/drw_bundle/repo.bundle doomed-run-early-warning && cd doomed-run-early-warning
bash scripts/offline_bundle.sh verify /data/drw_bundle              # sha256 of every file
bash scripts/offline_bundle.sh load   /data/drw_bundle              # docker load, .venv, runs/vllm-venv
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 LITELLM_LOCAL_MODEL_COST_MAP=True UV_OFFLINE=1
export MODEL=/data/drw_bundle/model/gpt-oss-20b VLLM_BIN=$PWD/runs/vllm-venv/bin/vllm

# 3. Start the servers (inside tmux, so they survive a closed terminal).
#    One server per GPU group: a 24 GB GPU alone, 15 GB GPUs in pairs. Check numbering with nvidia-smi.
#    Example, 8 x 15 GB (0-7) + 4 x 24 GB (8-11) = 8 servers:
tmux new -s serve
bash scripts/serve_replicas.sh start "0,1 2,3 4,5 6,7 8 9 10 11"
#    T4 / Turing GPUs (no vLLM support): ENGINE=llamacpp GGUF=/data/drw_bundle/model/gguf/<file>.gguf
bash scripts/serve_replicas.sh check                                # each server must return a tool call

# 4. Check the GPUs and servers once: every server up, 17*23 = 391, a tool call, no alerts
python3 scripts/monitor_gpus.py

# 5. Gold-patch check of the task images on this machine -> runs/gold_check/tasks_ok.txt
uv run --offline python scripts/check_gold_offline.py runs/gold_check --workers 8

# 6. Pilot (20 dev tasks x 2 runs x 2 arms; not analysed). Switch rule: control resolve < 15% -> see docs/gpu_runbook.md
tmux new -s run
uv run --offline python scripts/run_experiment.py --out runs/pilot --tasks dev --limit-tasks 20 --runs 2 \
    --offline --api-base $(cat runs/servers/api_bases.txt) --workers 16 --jobs-per-task 2

# 7. Confirmatory run (110 tasks x 5 runs x 2 arms)
uv run --offline python scripts/run_experiment.py --out runs/exp1 --tasks @runs/gold_check/tasks_ok.txt --runs 5 \
    --offline --api-base $(cat runs/servers/api_bases.txt) --workers 16 --jobs-per-task 2

# 8. Monitors, each in its own tmux window (exit code 2 = alert)
uv run --offline python scripts/monitor_experiment.py runs/exp1 --every 900 --recheck 3
python3 scripts/monitor_gpus.py --run runs/exp1 --every 300 --restart-dead
tail -f runs/exp1/runner.log

# 9. After a crash, reboot or Ctrl-C: restart servers if needed (step 3), then rerun the step 7 command as is.
bash scripts/serve_replicas.sh restart 8003                         # one server, with its saved command
bash scripts/serve_replicas.sh stop                                 # all servers, when done

# 10. Analyse once, after all jobs are in
uv run --offline python scripts/analyze_experiment.py runs/exp1
```

**Your machine: 96 CPUs, 377 GB RAM, 8 × T4 (15 GB).** CPU and RAM are more than enough. The GPUs set
the plan:

- vLLM does not run gpt-oss on T4 (Turing), so the engine is llama.cpp with the same MXFP4 weights
  (GGUF, ~12 GB). Build the bundle with `ENGINE=llamacpp SKIP=vllm`: it then includes a llama-server
  built for CUDA (`scripts/build_llamacpp.sh`), which needs only the NVIDIA driver (≥ 535) on the machine.
- One T4 holds the weights but not a 131k-token context. Default: **4 servers on GPU pairs, 3
  conversations each** (12 at a time, full context, no change to the pre-registered setup).
- Faster option, if it fits: 8 single-GPU servers with an 8-bit KV cache. Same model weights, slightly
  different attention numerics (same in both arms). Check with `fit` before choosing it.

**Weights already on the machine** (`basemodels/openai_gpt-oss-20b`). `serve_replicas.sh` looks
for that folder as given, then under the repository, its parent folder and `$HOME`; another place is
set with `MODEL_DIR=<path>`. vLLM loads the folder directly. For llama.cpp:

- a `.gguf` file in the folder is used as is;
- otherwise the safetensors are converted to GGUF once (`scripts/prepare_gguf.sh`, offline, ~5–15 min,
  ~13 GB) into `runs/models/gpt-oss-20b.gguf`. Expert weights stay MXFP4; a `.info` file records the
  sha256 of the source and the result. Later starts reuse the file.

The bundle then does not carry the weights (`SKIP=model`). It carries llama-server and the
converter with its Python wheels.

```bash
# bundle (internet machine): no weights, no vLLM; includes llama-server (CUDA, T4) + GGUF converter
ENGINE=llamacpp SKIP=vllm,model bash scripts/offline_bundle.sh make /big/disk/drw_bundle
# office machine, after verify + load (step 2 above; load also creates runs/convert-venv)
export ENGINE=llamacpp LLAMA_BIN=/data/drw_bundle/llama/llama-server   # weights: basemodels/openai_gpt-oss-20b
LLAMA_PARALLEL=3 bash scripts/serve_replicas.sh fit "0,1"     # default plan; first run converts the weights
LLAMA_PARALLEL=1 LLAMA_EXTRA="-fa on -ctk q8_0 -ctv q8_0" bash scripts/serve_replicas.sh fit "0"   # faster plan
# default plan: 4 servers x 3 conversations; runner sends exactly 12 jobs at a time (one task per server)
LLAMA_PARALLEL=3 bash scripts/serve_replicas.sh start "0,1 2,3 4,5 6,7"
uv run --offline python scripts/run_experiment.py --out runs/exp1 --tasks @runs/gold_check/tasks_ok.txt --runs 5 \
    --offline --api-base $(cat runs/servers/api_bases.txt) --workers 4 --jobs-per-task 3
# faster plan, only if its fit passed: 8 servers x 1 conversation
#   LLAMA_PARALLEL=1 LLAMA_EXTRA="-fa on -ctk q8_0 -ctv q8_0" bash scripts/serve_replicas.sh start "0 1 2 3 4 5 6 7"
#   ... --workers 8 --jobs-per-task 1
```

Keep the number of jobs in flight equal to the number of llama.cpp conversation slots: an extra
conversation evicts another's cached prompt, which then has to be recomputed. Expected time for
1,180 runs on 8 T4s: roughly 1.5–2.5 days on the default plan, perhaps a third less on the faster plan
(output tokens per run for gpt-oss-20b are not known yet; the pilot measures them and
`monitor_experiment.py` prints the ETA). Disk: check `df -h` on Docker's folder; 500 GB free is enough.

**What `monitor_gpus.py` checks** (every `--every` seconds; history in `runs/servers/gpu_monitor.jsonl`,
latest in `runs/servers/gpu_status.json`):

- `gpu_idle`: a GPU under 5% use for 3 checks in a row while its server has jobs in progress.
- `server_down`, `process_gone`: `/health` fails, or the server process has exited.
- `server_stalled`: requests running but no new tokens since the last check (from `/metrics`).
- `wrong_output`: canary requests at temperature 0 per server: "What is 17*23?" must contain 391,
  and a bash tool request must return a tool call with a command.
- `slow_server`: canaries take over 3× the median of the servers.
- `bad_outcomes`: a server's last-hour jobs are mostly errors, or none resolve while the others do.
- `gpu_hot`: over 87 °C.

It also prints per GPU: use, memory, power, temperature; per server: requests running and waiting,
KV cache use, prefix-cache hit rate, tokens per second, jobs in progress and last-hour results.
With `--restart-dead`, a server that is down or wrong in two checks in a row is restarted.

**Sizing.** With 8 servers, start with `--workers 16 --jobs-per-task 2`. Raise `--workers` while
KV cache use stays under ~90% and the CPU keeps up (each job runs a Docker container). Expected
time for 1,180 runs (pilot included): about 10–16 h on vLLM, 16–20 h on llama.cpp.

**Tested here without a GPU**: mock OpenAI-compatible servers and one real task image. Tested:
the run lock, failover from a dead server, graceful stop and resume, snapshots and logging, and
each `monitor_gpus.py` alert (fake `nvidia-smi`) including automatic restart. vLLM on the office GPUs
is not yet tested.

## 5. Repository map

| Path | Contents |
|---|---|
| `docs/BRIEF.md` | **Project brief**: approaches, what was done, results, customer usage |
| `docs/REPORT.md` | Full analysis log with every number |
| `docs/paper/draft.md` | Paper draft |
| `docs/decisions.md` | Dated decisions, including designs fixed before results |
| `docs/STATUS.md` | Status and open items |
| `docs/related_work.md` | Literature check |
| `src/drw/waste.py` | Waste rules (v1, v2) |
| `src/drw/analyze.py` | Customer tool: `drw-waste` CLI and Python API |
| `src/drw/*.py` | Parsers for each log format |
| `scripts/` | Build and analysis scripts (usage in each docstring) |
| `results/` | All result files |
| `release/` | Run-level labels, splits and the within-(agent, task) evaluator |

Data licences: SWE-rebench and OpenHands trajectories are CC BY 4.0 (Nebius). Terminal-Bench and
SWE-bench trajectories come from their public leaderboards. Raw data is not committed.
