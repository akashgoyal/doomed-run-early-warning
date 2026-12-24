<!-- Transcribed by hand from a photo of results/app_live/exp1/live_extras.md on the office pod (2026-12-24).
     live_extras.json stays on the pod. -->
# Live extras (runs/exp1): 990 runs, trajectories missing 0

- control: 495 runs, tokens/run 2,331,009, wasted/run 273,376, pooled share 0.1173, mean run share 0.1195
  by detector: {"format_error": 0.0485, "exact_repeat": 0.0156, "repeated_error": 0.0108, "redundant_view": 0.0371, "timeout": 0.007, "output_overflow": 0.0072}
- intervene: 495 runs, tokens/run 2,388,687, wasted/run 368,260, pooled share 0.1542, mean run share 0.1573
  by detector: {"format_error": 0.0461, "exact_repeat": 0.0239, "repeated_error": 0.0092, "redundant_view": 0.0753, "timeout": 0.0065, "output_overflow": 0.0101}
- token check: {"runner_total_equals_assistant_only": 1.0, "format_error_calls_per_run": {"control": 2.52, "intervene": 2.48}, "share_of_tokens_in_format_error_calls": 0.0473, "token_ratio_all_calls": {"estimate": 1.025, "ci95": [0.937, 1.121]}, "token_ratio_assistant_only": {"estimate": 1.027, "ci95": [0.942, 1.125]}}
- wasted tokens per run, intervene - control: {"estimate": 94883.8, "ci95": [54879.4, 135606.4]}
- control, within-task AUROC for failure: {"waste_rate": {"mixed_tasks": 28, "auroc": 0.606, "ci95": [0.493, 0.704]}, "wasted_token_share": {"mixed_tasks": 28, "auroc": 0.627, "ci95": [0.521, 0.727]}, "log_steps": {"mixed_tasks": 28, "auroc": 0.532, "ci95": [0.435, 0.629]}}
- control, task vs run share: {"waste_rate_rank": {"task": 0.141, "run": 0.859}, "resolved": {"task": 0.32, "run": 0.68}}
