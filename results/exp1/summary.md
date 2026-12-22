<!-- Transcribed by hand from a screenshot of results/exp1/summary.md on the office pod (2026-12-22);
     the pod cannot push. analysis.json and the raw runs stay on the pod. -->
# Experiment 1 analysis (runs/exp1)

Tasks paired: 99; runs: 990; rows read: 990, duplicates 0, removed as infra error 0; jobs per task {10: 99}.

| Outcome (intervene vs control) | Estimate [95% CI] |
|---|---|
| Token ratio (primary cost) | 1.027 [0.938, 1.125] |
| Resolve rate diff (primary safety, margin -4 pts) | -0.8 pts [-4.0, +2.2] |
| Steps per run | 3.406 [-0.356, 7.315] |
| Wasted steps per run | 4.180 [3.355, 5.103] |
| Interventions per run | 8.737 [7.984, 9.483] |
| Step-limit exits | +0.0 pts [+0.0, +0.0] |
| Repeated-format exits | -1.0 pts [-6.3, +4.4] |
| pass@k | -2.0 pts [-9.1, +5.1] |

**Cost saving claimed:** False. **Non-inferior:** False.

Per arm: control: runs 495, resolved 0.1192, tokens 2218009.1515, steps 76.7939, wasted 8.8586, intervened 0.0, step_limit_exit 0.0, format_exit 0.2404; intervene: runs 495, resolved 0.1111, tokens 2278518.8141, steps 80.2, wasted 13.0384, intervened 8.7374, step_limit_exit 0.0, format_exit 0.2303

## Per parse-error rule
- in_run_format_error: 73 tasks, token ratio 1.019 [0.915, 1.132], resolve diff -0.3 pts [-3.6, +2.7]
- resample_then_drop: 26 tasks, token ratio 1.058 [0.875, 1.298], resolve diff -2.3 pts [-10.8, +5.4]
- rows per rule: {'in_run_format_error': {'control': 365, 'intervene': 365}, 'resample_then_drop': {'control': 130, 'intervene': 130}}
- new rule, server parse errors (intervene/control, p): {'intervene': 127, 'control': 133, 'p_two_sided': 0.7566}
- new rule, runs with any: {'intervene': 57, 'control': 59, 'p_two_sided': 0.9261}
- old rule, dropped attempts: {'intervene': 18, 'control': 15, 'p_two_sided': 0.7283}

## Behaviour after a trigger (same waste within 3 steps)
- exact_repeat: control {'events': 592, 'same_waste_within_3': 0.1368}, intervene {'events': 948, 'same_waste_within_3': 0.2447}
- redundant_view: control {'events': 1751, 'same_waste_within_3': 0.3181}, intervene {'events': 3095, 'same_waste_within_3': 0.6675}
- repeated_error: control {'events': 466, 'same_waste_within_3': 0.1631}, intervene {'events': 282, 'same_waste_within_3': 0.1135}
- trajectories missing: 0

## Heterogeneity (exploratory, control-waste tercile)
- low: {'tasks': 33, 'token_ratio': {'estimate': 1.3216, 'ci95': [1.1272, 1.5665]}, 'resolved_diff': {'estimate': -0.0182, 'ci95': [-0.0727, 0.0303]}}
- mid: {'tasks': 33, 'token_ratio': {'estimate': 1.0915, 'ci95': [0.9643, 1.2241]}, 'resolved_diff': {'estimate': -0.0182, 'ci95': [-0.0909, 0.0485]}}
- high: {'tasks': 33, 'token_ratio': {'estimate': 0.8674, 'ci95': [0.758, 1.0076]}, 'resolved_diff': {'estimate': 0.0121, 'ci95': [-0.0121, 0.0424]}}

Exit statuses: {'Submitted': 757, 'RepeatedFormatError': 233}; rows with 0 tokens: 0
