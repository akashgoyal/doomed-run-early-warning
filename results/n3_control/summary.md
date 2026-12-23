<!-- Transcribed by hand from a photo of results/n3_control/summary.md on the office pod (2026-12-23). -->
# N3 positive control: StopLoss on a sample of its own training windows

Diagnostic only (not pre-registered); N3's verdict is unchanged. Training windows, so this tests
the scoring pipeline, not generalisation.

```
{
 "windows": 4157,
 "scored": 4157,
 "tasks": 300,
 "labels": {"ABORT": 3108, "DELIVER": 148, "CONTINUE": 901},
 "auroc_abort": 0.8650433764828427,
 "mean_p_abort": {"ABORT": 0.8114845775183086, "DELIVER": 0.48882204455518424, "CONTINUE": 0.46411824089552844},
 "token_count_mismatch": 2,
 "note": "StopLoss training windows (seen in training): checks the pipeline, not generalisation"
}
```
