# E3 analysis (runs/e3_20b)

Transcribed from a photo of the pod's results/e3_20b/summary.md (2026-12-26); the pod cannot push.

Checks: {"plan_jobs": 1544, "rows": 1544, "runner_errors": 1, "prefixes": 386, "faithful_share_by_k": {"5": 0.536, "20": 0.385, "40": 0.234}, "state_faithful_share_by_k (post hoc)": {"5": 0.986, "20": 0.911, "40": 0.775}}

| k | prefixes | F_k [95% CI] | A*_k [95% CI] | A*_k implied | waste-rate AUROC [95% CI] | waste OR/step [95% CI] | branch success |
|---|---|---|---|---|---|---|---|
| 5 | 75 | 0.228 [0.037, 0.441] | 0.623 [0.449, 0.805] | 0.795 | 0.456 [0.317, 0.58] | 1.656 [0.393, 6.209] | 0.337 |
| 20 | 52 | 0.294 [-0.006, 0.629] | 0.741 [0.515, 0.955] | 0.83 | 0.5 [0.333, 0.638] | 1.052 [0.812, 1.816] | 0.404 |
| 40 | 26 | 0.92 [0.281, 1.734] | 0.636 [0.469, 1.0] | 0.971 | 0.591 [0.214, 0.819] | 1.067 [0.59, 86769.097] | 0.385 |
| 5 (all) | 140 | 0.189 [0.058, 0.326] | 0.627 [0.528, 0.724] | 0.773 | 0.444 [0.373, 0.51] | 1.218 [0.635, 2.747] | 0.287 |
| 20 (all) | 135 | 0.249 [0.113, 0.406] | 0.712 [0.604, 0.817] | 0.803 | 0.409 [0.326, 0.493] | 1.114 [0.953, 1.248] | 0.331 |
| 40 (all) | 111 | 0.437 [0.268, 0.641] | 0.771 [0.662, 0.872] | 0.886 | 0.469 [0.34, 0.586] | 0.958 [0.864, 1.065] | 0.348 |
| 5 (state-faithful, post hoc) | 138 | 0.191 [0.053, 0.324] | 0.638 [0.531, 0.743] | 0.775 | 0.435 [0.37, 0.504] | 1.164 [0.53, 2.811] | 0.284 |
| 20 (state-faithful, post hoc) | 123 | 0.26 [0.112, 0.434] | 0.718 [0.597, 0.832] | 0.808 | 0.414 [0.327, 0.505] | 1.123 [0.979, 1.286] | 0.333 |
| 40 (state-faithful, post hoc) | 86 | 0.506 [0.296, 0.744] | 0.794 [0.649, 0.911] | 0.908 | 0.484 [0.35, 0.608] | 0.963 [0.833, 1.089] | 0.354 |

Reading (fixed in advance): A*_k >= 0.7 at some k: the information is in the prefix; compare with the monitors (pre-registered reversal case).

Post hoc (added after the first status showed half the replays unfaithful, before any outcome was looked at): 'state-faithful' also keeps prefixes whose replay differed only in the output of read-only commands (drw.branching.read_only). The fixed reading applies to the main rows only.
