# Wasted effort in coding-agent runs

Does an LLM coding agent waste effort (loops, repeated commands, undo-redo edits), how much does that cost, and does waste predict failure on the *same task*?

Data: SWE-bench Verified trajectories from mini-SWE-agent (one fixed scaffold, ~47 models). Raw data is not committed; rebuild it with:

```
uv sync
git clone https://github.com/SWE-bench/experiments && git -C experiments checkout $(cat data/experiments_commit.txt)
uv run python scripts/download.py experiments data/raw
```

Also used: SWE-rebench leaderboard trajectories (common scaffold and vendor CLIs, 5 runs per task;
`scripts/download_rebench.sh`) and Terminal-Bench 2.0 trajectories (Terminus-2 with 8 models, plus 11 other harnesses; 5 runs per
task; `uv run python scripts/download_tb2.py`), and the Nebius OpenHands corpus (one open-weights
model, 6,306 tasks, ~10.6 attempts each; `scripts/build_openhands.py`). Full rebuild steps are in `docs/REPORT.md` ("Reproduce").

See `docs/decisions.md` and `docs/STATUS.md`.
