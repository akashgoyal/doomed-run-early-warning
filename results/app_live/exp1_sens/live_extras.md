<!-- Transcribed by hand from a photo of results/app_live/exp1_sens/live_extras.md on the office pod (2026-12-24).
     These are the 26 rerun old-rule tasks only (row C of results/exp1_sens/summary.md). -->
# Live extras (runs/exp1_sens): 260 runs, trajectories missing 0

- control: 130 runs, tokens/run 1,740,731, wasted/run 192,136, pooled share 0.1104, mean run share 0.1194
  by detector: {"format_error": 0.0443, "exact_repeat": 0.0128, "repeated_error": 0.0122, "redundant_view": 0.0356, "timeout": 0.0089, "output_overflow": 0.0061}
- intervene: 130 runs, tokens/run 2,057,583, wasted/run 318,249, pooled share 0.1547, mean run share 0.1553
  by detector: {"format_error": 0.0492, "exact_repeat": 0.0224, "repeated_error": 0.0078, "redundant_view": 0.0706, "timeout": 0.0107, "output_overflow": 0.0093}
- token check: {"runner_total_equals_assistant_only": 1.0, "format_error_calls_per_run": {"control": 2.17, "intervene": 2.52}, "share_of_tokens_in_format_error_calls": 0.047, "token_ratio_all_calls": {"estimate": 1.182, "ci95": [1.022, 1.37]}, "token_ratio_assistant_only": {"estimate": 1.176, "ci95": [1.013, 1.36]}}
- wasted tokens per run, intervene - control: {"estimate": 126113.2, "ci95": [71652.0, 175941.0]}
- control, within-task AUROC for failure: {"waste_rate": {"mixed_tasks": 5, "auroc": 0.591, "ci95": [0.273, 0.85]}, "wasted_token_share": {"mixed_tasks": 5, "auroc": 0.545, "ci95": [0.25, 0.8]}, "log_steps": {"mixed_tasks": 5, "auroc": 0.227, "ci95": [0.05, 0.385]}}
- control, task vs run share: {"waste_rate_rank": {"task": 0.155, "run": 0.845}, "resolved": {"task": 0.596, "run": 0.404}}
