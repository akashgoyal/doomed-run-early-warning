#!/usr/bin/env bash
# Download SWE-rebench leaderboard trajectories (python_spring2026 + multilingual_2026_07) at the pinned HF commit.
# Usage: bash scripts/download_rebench.sh data/raw_rebench
set -euo pipefail
OUT=${1:-data/raw_rebench}
SHA=$(cat "$(dirname "$0")/../data/rebench_commit.txt")
mkdir -p "$OUT"
for i in $(seq -f "%05g" 0 36); do
  curl -sfL --retry 4 -o "$OUT/py-$i.parquet" \
    "https://huggingface.co/datasets/nebius/SWE-rebench-leaderboard-trajectories/resolve/$SHA/data/python_spring2026/train-$i-of-00037.parquet"
done
for i in $(seq -f "%05g" 0 8); do
  curl -sfL --retry 4 -o "$OUT/ml-$i.parquet" \
    "https://huggingface.co/datasets/nebius/SWE-rebench-leaderboard-trajectories/resolve/$SHA/data/multilingual_2026_07/train-$i-of-00009.parquet"
done
