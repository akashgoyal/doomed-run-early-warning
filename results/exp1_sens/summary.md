<!-- Transcribed by hand from a screenshot of results/exp1_sens/summary.md on the office pod (2026-12-22).
     The last-but-one line on the pod read "Conclusions unchanged in A and B: {'cost_saving_claimed': True,
     'non_inferior': False}", meaning same-verdict-as-primary flags; the script now prints the verdicts. -->
# Experiment 1 sensitivity analysis (parse-error rule)

Old-rule tasks rerun: 26; (task, run) pairs with a dropped attempt: 28; missing in rerun: 0; rerun rows 260, jobs per task {10: 26}.

| Dataset | Tasks | Token ratio [95% CI] | Resolve diff, pts [95% CI] | Wasted steps diff [95% CI] |
|---|---|---|---|---|
| Primary (as recorded) | 99 | 1.027 [0.938, 1.125] | -0.8 [-4.0, +2.2] | +4.18 [+3.36, +5.10] |
| A: dropped pairs replaced | 99 | 1.030 [0.944, 1.125] | -0.2 [-3.6, +3.0] | +4.13 [+3.29, +4.95] |
| B: old-rule tasks replaced | 99 | 1.050 [0.962, 1.145] | +0.4 [-2.6, +3.6] | +4.42 [+3.57, +5.24] |
| C: rerun alone (old-rule tasks) | 26 | 1.176 [1.017, 1.358] | +2.3 [-4.6, +10.0] | +4.70 [+3.26, +6.12] |
| C: old rows, same tasks | 26 | 1.058 [0.875, 1.298] | -2.3 [-10.8, +5.4] | +3.78 [+2.24, +5.41] |

Verdicts (cost saving claimed / non-inferior): primary False / False; A False / True; B False / True
Rerun parse errors: {'rows_per_rule': {'in_run_format_error': {'control': 130, 'intervene': 130}}, 'new_rule_parse_errors': {'intervene': 30, 'control': 37, 'p_two_sided': 0.4638}, 'new_rule_runs_with_parse_error': {'intervene': 16, 'control': 23, 'p_two_sided': 0.3368}, 'old_rule_dropped_attempts': {'intervene': 0, 'control': 0, 'p_two_sided': None}}
