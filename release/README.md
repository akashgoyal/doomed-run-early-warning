# Release: run-level waste labels and a within-(agent, task) evaluation harness

Built by `scripts/build_release.py data release`. Not yet public: the repository is private, and
redistribution of fields derived from each source must be checked against that source's licence
first (see "Sources").

## Files

| File | What |
|---|---|
| `runs_labels.parquet` | One row per run, 124,691 runs over 8 datasets. |
| `splits.parquet` | Canonical 5-fold task split: `fold = sha256("dataset\|instance_id") mod 5`. Train on folds ≠ k, test on fold k. Tasks never cross folds. |
| `eval_within.py` | Standalone harness (numpy and pandas). Scores AUROC for failure at four levels: pooled, same task, same agent, same agent and task. |
| `MANIFEST.json` | Per-dataset counts: runs, agents, tasks, resolve rate, mixed (agent, task) groups, label coverage. |

## `runs_labels.parquet` columns

- `dataset`: swebench (SWE-bench Verified, one attempt per agent), rebench, rebench_ml, cli,
  cli_ml, tb2 (Terminal-Bench 2, Terminus-2), tb2h (Terminal-Bench 2, other harnesses), oh
  (OpenHands on SWE-rebench, one config, about 10 attempts per task).
- `trajectory_id`, `agent_config_id`, `instance_id`, `run_index`.
- `resolved` (hidden tests), `exit_status`, `n_steps`.
- `n_wasted_v1`, `n_wasted_v2`: wasted-step counts, from the six causal v1 rules and the v2 final
  detectors. Held-out precision is 0.79 (v1) and 0.91 (v2); recall is about 0.3
  (`results/labelling_v2/README.md`).
- `v1_<type>`, `v2_<type>`: per-type counts.
- `waste_rate_v1`, `waste_rate_v2`: the counts divided by `n_steps`.
- `tok_*`: token totals. `tok_wasted_direct` and `tok_wasted_upper` are wasted tokens, and
  `tok_share_*` their shares. `token_method` is `exact` or `estimate`, as in REPORT "Wasted tokens".
  This is missing for OpenHands.

The step-level labels (one row per step, with each rule's flag) are in `data/<tag>_steps.parquet`.
They are rebuilt from the raw sources by the parsing scripts and are too large for this folder.

## Using the harness

```
python eval_within.py my_scores.csv --labels runs_labels.parquet
```

`my_scores.csv` has columns `dataset`, `trajectory_id` and `score`; a higher score means the run is
more likely to fail. The `same_agent_task` level is the protocol. It counts only (failed, solved)
pairs among parallel attempts of one agent on one task, so a score that only recognises the agent
or the task scores 0.5.

Reference values, all 7 multi-attempt datasets pooled, with a (dataset, task) cluster bootstrap:

| Score | same_task | same_agent_task |
|---|---|---|
| `waste_rate_v1` | 0.640 | 0.505 [0.494, 0.514] |
| `waste_rate_v2` | 0.640 | 0.515 [0.505, 0.526] |

These match `results/agent_level/run_level_null.json`, computed by separate code.

## Sources

- SWE-bench Verified: mini-SWE-agent leaderboard submissions, from SWE-bench/experiments at commit `40f164d5`.
- SWE-rebench and its multilingual set, and the vendor CLIs (other scaffolds in the same set): `nebius/SWE-rebench-leaderboard-trajectories` (CC-BY-4.0, HF commit in `data/rebench_commit.txt`).
- OpenHands: `nebius/SWE-rebench-openhands-trajectories`.
- Terminal-Bench 2: `harborframework/terminal-bench-2-leaderboard`.
