# Wasted effort in coding-agent runs

Does an LLM coding agent waste effort (loops, repeated commands, undo-redo edits), how much does that cost, and does waste predict failure on the *same task*?

Data: SWE-bench Verified trajectories from mini-SWE-agent (one fixed scaffold, ~47 models). Raw data is not committed; rebuild it with:

```
uv sync
git clone https://github.com/SWE-bench/experiments && git -C experiments checkout $(cat data/experiments_commit.txt)
uv run python scripts/download.py experiments data/raw
```

See `docs/decisions.md` and `docs/STATUS.md`.
