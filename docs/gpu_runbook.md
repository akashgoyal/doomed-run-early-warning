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
