# E4 analysis (20b_medium=runs/exp1, 20b_low=runs/e4_20b_low)

Transcribed from a photo of pod 2's results/e4/summary.md (2026-12-26). Interim: two of the five
cells (20b high, Gemma and 120b medium to come).

Tasks in every cell: 99

| cell | runs | resolved | steps | waste rate | wasted steps | tokens/run | format exits |
|---|---|---|---|---|---|---|---|
| 20b_medium | 495 | 0.1192 | 76.8 | 0.1195 | 8.86 | 2218009 | 0.2404 |
| 20b_low | 495 | 0.0141 | 27.4 | 0.2336 | 5.98 | 253210 | 0.5778 |

Variance shares (rank-transformed waste rate; pass/fail):

| outcome | agent | task | agent + task | agent x task cells | run |
|---|---|---|---|---|---|
| waste_rank | 0.297 | 0.114 | 0.411 | 0.501 | 0.499 |
| resolved | 0.044 | 0.266 | 0.311 | 0.455 | 0.545 |

Contrasts (b minus a, per-task means, task bootstrap):

| contrast | waste rate [95% CI] | resolved [95% CI] |
|---|---|---|
| 20b_low->20b_medium | -0.1141 [-0.1289, -0.1008] | 0.1051 [0.0687, 0.1434] |

Predictions (fixed in advance): {"waste: agent share > task share": true, "pass/fail: task share > agent share": true}
