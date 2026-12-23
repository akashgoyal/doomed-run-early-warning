<!-- Transcribed by hand from a photo of results/n3/summary.md on the office pod (2026-12-23);
     the pod cannot push. analysis.json and the scores stay on the pod (runs/n3/scores.jsonl). -->
# N3: StopLoss (Qwen2.5-7B-Instruct, seed 0) on our SWE-rebench runs

Checks: {'windows': 62412, 'scored': 62412, 'missing': 0, 'token_count_mismatch': 8, 'readout_outside_top': 52, 'p3_median': 0.9997, 'p3_min': 0.9926, 'middle_omitted_share': 0.0046, 'runs': 15344, 'agents': 28, 'tasks': 110}

AUROC for failure [95% CI]; 0.5 = chance.

| k | runs | fail rate | pooled | same task | same agent | same agent & task |
|---|---|---|---|---|---|---|
| 5 | 15344 | 0.55 | 0.539 [0.472, 0.603] | 0.483 [0.467, 0.500] | 0.545 | 0.501 [0.481, 0.522] |
| 11 | 15057 | 0.55 | 0.531 [0.464, 0.595] | 0.501 [0.485, 0.517] | 0.534 | 0.505 [0.483, 0.527] |
| 20 | 13630 | 0.56 | 0.525 [0.462, 0.591] | 0.511 [0.495, 0.528] | 0.526 | 0.512 [0.487, 0.535] |
| 32 | 11040 | 0.57 | 0.520 [0.453, 0.586] | 0.481 [0.460, 0.505] | 0.523 | 0.509 [0.485, 0.533] |
| 50 | 7341 | 0.60 | 0.522 [0.442, 0.597] | 0.493 [0.471, 0.514] | 0.525 | 0.504 [0.474, 0.534] |

Without the repositories in StopLoss's training data:

| k | runs | tasks | pooled | same task | same agent | same agent & task |
|---|---|---|---|---|---|---|
| 5 | 8928 | 64 | 0.585 [0.495, 0.670] | 0.477 [0.457, 0.500] | 0.596 | 0.506 [0.478, 0.533] |
| 11 | 8776 | 64 | 0.575 [0.490, 0.656] | 0.487 [0.466, 0.508] | 0.584 | 0.507 [0.480, 0.533] |
| 20 | 7958 | 64 | 0.573 [0.486, 0.654] | 0.505 [0.484, 0.528] | 0.579 | 0.517 [0.485, 0.549] |
| 32 | 6440 | 64 | 0.566 [0.482, 0.649] | 0.485 [0.456, 0.513] | 0.572 | 0.525 [0.492, 0.561] |
| 50 | 4169 | 64 | 0.594 [0.505, 0.681] | 0.514 [0.484, 0.540] | 0.596 | 0.512 [0.473, 0.554] |

LoRA check (adapter on vs off, same windows): {'windows': 500, 'mean_abs_diff': 0.6664, 'corr': -0.0673}
