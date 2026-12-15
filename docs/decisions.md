# Decision log

| Date | Decision | Why |
|---|---|---|
| 2026-12-15 | Switch from the learned context pruner to a wasted-effort study (#8 leading), with a same-task failure test (#1 folded in). | User approved. Early failure prediction alone is crowded and the papers checked report near-chance same-task AUROC. |
| 2026-12-15 | Work autonomously in the cloud: take the recommended option at each step instead of stopping at checkpoints. Push to a private GitHub repo after each step. | User instruction; overrides the original plan's "stop at checkpoints" and "never push" rules. |
| 2026-12-15 | Data: SWE-bench Verified mini-SWE-agent trajectories (47 submissions, ~500 tasks each, one fixed bash-only scaffold) from the public SWE-bench experiments S3 bucket, pinned to experiments commit in `data/experiments_commit.txt`. | HuggingFace (Nebius set) is blocked by this session's network. This set fixes the scaffold and gives dozens of labelled runs per task, which the same-task test needs. |
| 2026-12-15 | Spend $0 on model APIs for now (no LLM-judge baseline). | No keys provided and no budget cap approved. |
