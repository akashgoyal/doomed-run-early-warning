# Live extras (runs/e4_20b_low): 495 runs, trajectories missing 0

Transcribed from a photo (2026-12-26).

- control: 495 runs, tokens/run 301,087, wasted/run 67,043, pooled share 0.2227, mean run share 0.2506
  by detector: {"format_error": 0.159, "exact_repeat": 0.0222, "repeated_error": 0.0247, "redundant_view": 0.018, "timeout": 0.0057, "output_overflow": 0.007}
- token check: {"runner_total_equals_assistant_only": 1.0, "format_error_calls_per_run": {"control": 3.65}, "share_of_tokens_in_format_error_calls": 0.159, "token_ratio_all_calls": {}, "token_ratio_assistant_only": {}}
- wasted tokens per run, intervene - control: {}
- control, within-task AUROC for failure: {"waste_rate": {"mixed_tasks": 6, "auroc": 0.846, "ci95": [0.583, 1.0]}, "wasted_token_share": {"mixed_tasks": 6, "auroc": 0.885, "ci95": [0.708, 1.0]}, "log_steps": {"mixed_tasks": 6, "auroc": 0.538, "ci95": [0.25, 0.833]}}
- control, task vs run share: {"waste_rate_rank": {"task": 0.101, "run": 0.899}, "resolved": {"task": 0.06, "run": 0.94}}
