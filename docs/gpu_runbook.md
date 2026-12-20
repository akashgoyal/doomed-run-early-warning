# Running the intervention experiment on a GPU machine

What's needed: one GPU with ≥40 GB (H100 or A100 80 GB recommended), Docker, about 100 GB free
disk, and a Docker Hub account. Everything except the GPU run was tested in the cloud container:
- the scorer against published outcomes;
- a scripted end-to-end run;
- the litellm path against a mock OpenAI server.

```bash
git clone https://github.com/akashgoyal/doomed-run-early-warning && cd doomed-run-early-warning
uv sync                                   # pins mini-swe-agent 2.4.6
docker login                              # anonymous pulls hit 429 after a few task images

# 1. task metadata (images are pulled per task by the runner)
mkdir -p data/rebench_tasks && for f in test 2025_11 2025_12 2026_01 2026_02 2026_03; do
  n=$([ $f = test ] && echo test-00000-of-00001 || echo $f-00000-of-00001)
  curl -sL -o data/rebench_tasks/$f.parquet \
    https://huggingface.co/datasets/nebius/SWE-rebench-leaderboard/resolve/main/data/$n.parquet; done
# data/rebench_runs.parquet is in the repo (task list = the 110 Python tasks)

# 2. serve the model (separate shell). Pin the vLLM version you use in docs/decisions.md.
#    Tool-call flags differ between vLLM versions: check that a test chat call with a tool returns tool_calls.
uvx vllm serve openai/gpt-oss-20b --port 8000 --max-model-len 131072 \
    --enable-auto-tool-choice --tool-call-parser openai --gpu-memory-utilization 0.9

# 3. pilot: 20 dev tasks x 2 attempts x 2 arms (discarded from the analysis)
uv run python scripts/run_experiment.py --out runs/pilot --tasks dev --limit-tasks 20 --runs 2 \
    --model hosted_vllm/openai/gpt-oss-20b --api-base http://localhost:8000/v1 --workers 8 --prune-images
uv run python scripts/analyze_experiment.py runs/pilot
# switch rule: if control resolve < 15%, serve Qwen/Qwen3.6-35B-A3B instead and use it as primary

# 4. confirmatory run: all 110 tasks x 5 attempts x 2 arms
uv run python scripts/run_experiment.py --out runs/exp1 --tasks all --runs 5 \
    --model hosted_vllm/openai/gpt-oss-20b --api-base http://localhost:8000/v1 --workers 8 --prune-images
uv run python scripts/analyze_experiment.py runs/exp1 results/exp1_analysis.json
```

Notes:
- The runner resumes: finished (task, arm, run) jobs in `results.jsonl` are skipped.
- If the machine routes traffic through a proxy, set `NO_PROXY=localhost,127.0.0.1` so litellm
  reaches vLLM directly.
- One task (`reframe-hpc__reframe-3660_interface`) has tests that clone from GitHub. They fail
  without internet inside the containers, even for the gold patch.
- Commit `runs/*/results.jsonl` and the analysis JSON. The trajectories are large: compress them
  or keep them outside git.

## Office GPU machine without internet during the run (multi-GPU, offline bundle)

Everything the run needs is packed beforehand on a machine with internet, copied over, verified and
loaded. During the run nothing is downloaded. The runner refuses to start until all task images
are loaded.

**Why Docker at all.** The model only writes commands. Each agent run needs the task's repository
at the right commit, with that project's dependencies, to execute those commands and finally the
hidden tests. SWE-rebench ships that environment as one Docker image per task (110 images).

```bash
# A. On a machine WITH internet (Linux x86_64, Docker, ~250 GB free for pulled images + ~85 GB bundle)
git clone https://github.com/akashgoyal/doomed-run-early-warning && cd doomed-run-early-warning
REVISION=<gpt-oss-20b HF commit> VLLM_VERSION=<pinned> ENGINE=vllm \
  bash scripts/offline_bundle.sh make /big/disk/drw_bundle      # add ENGINE=both for the llama.cpp GGUF too
# copy /big/disk/drw_bundle to the office machine (~85 GB: images ~60, model ~13, vLLM ~8, rest ~1)

# B. On the office machine (Docker + NVIDIA container runtime not needed: the model runs outside Docker)
bash scripts/probe_machine.sh > probe.txt                       # GPUs, CPU, disk, Docker
git clone /data/drw_bundle/repo.bundle doomed-run-early-warning && cd doomed-run-early-warning
bash scripts/offline_bundle.sh verify /data/drw_bundle          # sha256 of every file
bash scripts/offline_bundle.sh load   /data/drw_bundle          # docker load, .venv, runs/vllm-venv
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 LITELLM_LOCAL_MODEL_COST_MAP=True UV_OFFLINE=1
export MODEL=/data/drw_bundle/model/gpt-oss-20b VLLM_BIN=$PWD/runs/vllm-venv/bin/vllm

# C. One gpt-oss-20b server per GPU group: a 24 GB GPU alone, 15 GB GPUs in pairs (tensor parallel)
bash scripts/serve_replicas.sh start "6 7 0,1 2,3 4,5"          # example: two 24 GB + four 15 GB pairs
bash scripts/serve_replicas.sh check                            # model id + a tool-call test per server
# T4 / Turing GPUs: ENGINE=llamacpp LLAMA_BIN=/data/drw_bundle/llama/llama-server (weights from basemodels/openai_gpt-oss-20b,
#   converted to GGUF once; see README section 4, "Your machine")

# D. Gold-patch check on this machine, pilot, then the confirmatory run
uv run --offline python scripts/check_gold_offline.py runs/gold_check --workers 8   # gold passes, empty fails -> tasks_ok.txt
uv run --offline python scripts/run_experiment.py --out runs/pilot --tasks dev --limit-tasks 20 --runs 2 \
    --offline --api-base $(cat runs/servers/api_bases.txt) --workers 16 --jobs-per-task 2
uv run --offline python scripts/run_experiment.py --out runs/exp1 --tasks @runs/gold_check/tasks_ok.txt --runs 5 \
    --offline --api-base $(cat runs/servers/api_bases.txt) --workers 16 --jobs-per-task 2
uv run --offline python scripts/monitor_experiment.py runs/exp1 --every 900 --recheck 3   # second shell
```

- **Efficiency.**
  - vLLM prefix caching is on: an agent resends its conversation every call, so the server
    computes only the new tokens.
  - Each task is pinned to one server (`Router`) for all 10 of its jobs, so those calls hit that
    server's cache, including the shared task prompt.
  - A server listed twice in `--api-base` gets twice the share.
  - `--workers` is how many tasks run at once and `--jobs-per-task` how many of a task's jobs run
    in parallel. Start with workers = 2 × servers; raise it while GPU cache use (`/metrics`) and
    CPU allow.
- **No caching of answers or test results.** Every attempt is an independent sample, and every
  patch is tested in a fresh container.
- **Failover, stopping, logging, backups.**
  - A failing server is benched for `--bench-s` (600 s) and the task moves to another server.
  - The first Ctrl-C / SIGTERM drains (running jobs finish and are recorded); the second quits.
  - `<out>/runner.log` logs every job and error; `<out>/run_history.jsonl` every start;
    `<out>/snapshots/` holds a copy of `results.jsonl` every 30 min (last 48).
  - `<out>/.runner.lock` refuses a second runner on the same output folder.
  - Model calls time out after `--request-timeout` (900 s); mini-swe-agent retries a call 5 times
    (`MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT`) before the job counts as an infrastructure error.
- **GPU monitor** (`scripts/monitor_gpus.py --run runs/exp1 --every 300 --restart-dead`): idle GPUs
  while their server has jobs, dead, stalled or slow servers, wrong canary answers (17*23, a tool
  call), bad last-hour outcomes per server; restarts a server that is down or wrong twice in a row
  (`serve_replicas.sh restart <port>`, which reuses the saved `runs/servers/cmd_<port>.sh`).
- **Restarts.** Rerun the same command.
  - Finished jobs are kept, and jobs that were in progress rerun with the same seed.
  - Model-server and Docker failures are logged to `infra_errors.jsonl` and never counted as runs.
  - Leftover containers are removed on start.
- **Monitor** (`scripts/monitor_experiment.py`).
  - What it checks: progress and ETA, stuck jobs, infrastructure errors, pooled sanity checks
    (empty submissions, exit statuses), a per-server outlier test, arm pairing, integrity (unreadable
    lines, duplicates, missing trajectories, step counts that disagree with the log, zero-token runs)
    and optional patch re-tests for flaky tests.
  - It never compares the arms; that comparison is made once, by `scripts/analyze_experiment.py`.
  - Exit code 2 means an alert fired.
- **Tested here** (no GPU): a one-task bundle built, verified, loaded into a fresh checkout, then an
  offline run on two OpenAI-compatible mock servers with paired arms, routing and monitor.
  Later, also with mocks and the real tox-3904 image: run lock, failover from a dead server,
  graceful drain and resume, snapshots, and every GPU-monitor alert with a fake `nvidia-smi`,
  including automatic restart.
  Not yet tested: vLLM itself on the office GPUs, and the full 110-image bundle.

## Optional: re-score a published monitor (N3, StopLoss)

StopLoss (arXiv 2610.25525) releases fine-tuned 7B monitors (`TIGER-Lab/StopLoss-Qwen2.5-7B-Instruct`)
and code (github.com/TIGER-AI-Lab/StopLoss). It was trained on SWE-rebench runs, so first remove
our runs that appear in its `train.jsonl`. Then build windows from `data/rebench_steps.parquet` at
checks k = 5, 8, 11, ... with its `scripts/build_windows.py`, score them with
`scripts/score_windows.py`, and evaluate with `release/eval_within.py` at the same k as its paper.
This needs one GPU with at least 24 GB.

