# Post hoc (added 2026-12-24 after seeing the A6 output; stated in advance for E4): runs/e4_20b_low

Transcribed from a photo (2026-12-26).

Control arm, within-task AUROC for failure. Runs ending in RepeatedFormatError are failures by
construction (no submission) and carry many format-error flags.

- format_exit_share_of_failures: 0.586
- all_runs_waste_without_format_errors: {"mixed_tasks": 6, "auroc": 0.462, "ci95": [0.188, 0.792]}
- all_runs_wasted_token_share_without_format_errors: {"mixed_tasks": 6, "auroc": 0.558, "ci95": [0.346, 0.812]}
- all_runs_format_flag_rate: {"mixed_tasks": 6, "auroc": 0.808, "ci95": [0.5, 1.0]}
- submitted_runs_waste_rate: {"mixed_tasks": 5, "auroc": 0.667, "ci95": [0.111, 1.0]}
- submitted_runs_wasted_token_share: {"mixed_tasks": 5, "auroc": 0.75, "ci95": [0.333, 1.0]}
- submitted_runs_waste_without_format_errors: {"mixed_tasks": 5, "auroc": 0.542, "ci95": [0.273, 0.818]}
- submitted_runs_log_steps: {"mixed_tasks": 5, "auroc": 0.5, "ci95": [0.091, 0.909]}
