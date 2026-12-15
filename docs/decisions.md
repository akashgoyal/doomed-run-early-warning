# Decision log

| Date | Decision | Why |
|---|---|---|
| 2026-12-15 | Switch from the learned context pruner to a wasted-effort study (#8 leading), with a same-task failure test (#1 folded in). | User approved. Early failure prediction alone is crowded and the papers checked report near-chance same-task AUROC. |
| 2026-12-15 | Work autonomously in the cloud: take the recommended option at each step instead of stopping at checkpoints. Push to a private GitHub repo after each step. | User instruction; overrides the original plan's "stop at checkpoints" and "never push" rules. |
| 2026-12-15 | Data: SWE-bench Verified mini-SWE-agent trajectories (47 submissions, ~500 tasks each, one fixed bash-only scaffold) from the public SWE-bench experiments S3 bucket, pinned to experiments commit in `data/experiments_commit.txt`. | HuggingFace (Nebius set) is blocked by this session's network. This set fixes the scaffold and gives dozens of labelled runs per task, which the same-task test needs. |
| 2026-12-15 | Spend $0 on model APIs for now (no LLM-judge baseline). | No keys provided and no budget cap approved. |
| 2026-12-15 | Exclude the 5 mini-SWE-agent v0.0.0 submissions; use v1.0.0–v2.0.0 (39 submissions with data). | v0.0.0 stores SWE-agent-style `.traj` files with a different message layout, and 2 of its 5 lack per-task labels. Mixing scaffold eras would confound waste rates. |
| 2026-12-15 | Keep only submissions whose recomputed resolve rate is within 3 points of the leaderboard value and that cover ≥450 tasks. | Guards against wrong or partial labels. |
| 2026-12-15 | User is offline: proceed on recommended options and verify each step's output. | User instruction. |
| 2026-12-15 | No LLM inference in this phase. If needed later: quantized gpt-oss-20b on vLLM (user's recommendation), which needs a GPU environment. | This cloud machine has 4 CPUs, 15 GB RAM and no GPU. All detectors are rule-based. |
| 2026-12-15 | Drop `20260219_mini-v2.0.0_gpt-5-2-codex`. | Its trajectories are byte-identical to `20260217_mini-v2.0.0_gpt-5-2-high` and record gpt-5.2 as the model: a duplicate upload. No other duplicate pairs (hash check on one task across all submissions). |
| 2026-12-15 | Parser counts one step per executed action and takes format errors from the scaffold's own rejection message. | v2.0.0 allows several tool calls per model call, and it doesn't store rejected replies. Model-specific command syntax (e.g. minimax `<bash_code>`) made a regex-only parser report 99.9% false format errors. |
| 2026-12-15 | `exact_repeat` requires identical output (timings and addresses masked). `redundant_view` = read/search output ≥80% already shown since the last edit. | Audit: only 80% of same-command repeats returned the same output, and the old range-overlap view rule barely beat unflagged views (49% vs 33% mostly-seen). The new rules are information-novelty based. |
