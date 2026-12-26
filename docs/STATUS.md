# Status (updated 2026-12-26)

## Done
- Data: 36 mini-SWE-agent submissions on SWE-bench Verified, 17,965 labelled runs, 767k actions
  (`scripts/download.py`, `scripts/build_dataset.py`).
- Parser handles v1 text actions, v2 tool calls (chat and Responses layouts) and scaffold format
  rejections. Validated per submission: steps vs API calls, format-error rates.
- Six causal waste detectors, plus a content-based audit (`scripts/audit_detectors.py`,
  `results/detector_audit.json`, `results/detector_examples.md`).
- Main analysis (`scripts/analyze.py`): prevalence and cost, pooled vs same-task AUROC, a
  conditional logit with task strata and model fixed effects, prefix early warning on held-out
  tasks, and a stop rule vs a step-cap baseline (with bootstrap, `scripts/stop_rule_bootstrap.py`).
- Write-up: `docs/REPORT.md`.

- Multi-attempt data: SWE-rebench (28 configs × 110 tasks × 5 runs, 15,376 runs) plus 8 SWE-bench
  model families run 2–3 times. Same-model, same-task analysis with stop-rule bootstrap
  (`scripts/analyze_rebench.py`, `scripts/rebench_stop_bootstrap.py`, `scripts/analyze_swebench_repeats.py`).
- Reproducibility check: rebuilding the SWE-bench tables from raw and rerunning `analyze.py`
  reproduced 178/188 numbers exactly; the other 10 differ below 1e-4.
- Replication on SWE-rebench multilingual (13 configs × 111 tasks × 5 runs): same-model AUROC 0.53.
- Label audit (240 steps, labelled by Claude blind to flags, then reviewed with full run context):
  precision ≥0.95 for format_error, exact_repeat, redundant_view and timeout; repeated_error 0.45;
  output_overflow 0.00 (not waste). Recall is about 0.56 on SWE-bench and 0.42 on SWE-rebench, so
  prevalence is a lower bound (`scripts/score_labels.py`, `results/labelling/`).
- Agentic CLIs (Claude Code, Codex, Cursor, Junie; 3,080 Python + 1,665 multilingual runs, 5 per
  config × task): new converter `src/drw/cli.py`, `scripts/build_cli.py`. Waste 3.2% / 6.6% of
  actions; same-model AUROC 0.48 [0.44, 0.52] / 0.50 [0.45, 0.55]; effort level moves waste and
  success together (Opus 4.8: 7.7% → 1.2% waste, 53.6% → 63.2% resolved, low → xhigh); stop rule
  beats a cap on Python (+10.3 pts [+4.1, +16.8] at 2% loss), not on multilingual.
- Second label audit (173 steps, seed 11, `scripts/sample_cli_labelling.py`,
  `scripts/score_cli_labels.py`, `results/labelling_cli/`). CLI precision: exact_repeat 15/15,
  format_error 14/15, redundant_view 12/15, repeated_error 3/15, output_overflow 0/15. CLI recall is
  about 0.41. Timeouts were 1/8, which exposed two converter bugs; after the fix in `src/drw/cli.py`
  11 CLI timeout steps remain and all CLI results were rerun.
- Per-file redundancy variant (`w_redundant_view_pf`, `scripts/build_redundancy_pf.py`,
  `data/*_pf.parquet`). Its extra flags are 93% waste (28/30). It catches 5 of the first audit's 10
  misses, which lifts recall to about 0.78 (SWE-bench) and 0.71 (SWE-rebench). Same-task AUROCs
  move by at most 0.01 (`results/waste_sensitivity.json`). Kept as a sensitivity check.

- Full-text literature check (`docs/related_work.md`, `results/lit/`): 38 arXiv queries, 492
  candidates, 35 read in full. Two 2026 papers (2609.30725, 2611.07238) already measure coding-agent
  waste and its cost, so we are not first; ours is broader and validated. The within-task null
  replicates 2610.05572 and 2610.35971. The stop-rule claim needs a between/within-task
  decomposition.

- Stop-rule decomposition (`scripts/stop_decomposition.py`): the gain over a step cap is mostly
  between-task; within-task about +1 point, n.s. everywhere; pre-execution skipping saves 25–36%
  of compute at 1% loss. It also found an interpolation bug: the multilingual +5.9 at 1% was an
  artifact. Fixed in all stop-rule scripts via `analyze.matched_saving`; only stop-rule numbers
  changed.
- Methods groundwork:
  - Interventions in `src/drw/interventions.py` (exact-repeat collapse, per-file re-read
    compression, repeated-error nudge).
  - Offline replay: 4.9% of input context removed if behaviour were unchanged; up to 22.7% for
    loop-prone models.
  - SWE-rebench scorer `src/drw/rebench_eval.py`: 36/36 agreement with published outcomes,
    excluding one task that needs internet.
  - Runner `scripts/run_experiment.py`: smoke-tested end to end, with a scripted model and with
    litellm against a mock server.
  - Analysis script and pre-registration (`docs/methods_plan.md`).

- Terminal-Bench 2.0 (second benchmark family, terminal tasks): 8 Terminus-2 models × 89 tasks × 5
  attempts, 3,507 runs, 87.7k turns (`scripts/download_tb2.py`, `src/drw/tb2.py`,
  `scripts/build_tb2.py`, outputs in `results/tb2/`). Waste 11.8% of turns, 9.2% of spend per run.
  Same-model AUROC 0.53 [0.49, 0.57] (0.52–0.53 under every waste definition). Cross-model link
  weaker (ρ = −0.29; −0.64 for error-type waste only). Stop rule worse than a cap (−9.5 at 1%).
  Spot-check of 32 flags: exact_repeat 8/8, redundant_view 7/8, timeout 8/8, repeated_error 2/8
  (`results/tb2/label_audit.md`).

- Terminal-Bench 2.0, other harnesses: 11 configs whose trajectories are ATIF tool calls
  (Claude Code ×2, Gemini CLI, Judy ×2, NexAU, Wecode, vix, Terminus-KIRA ×2, Meta-Harness),
  4,832 runs, 185k actions (`src/drw/tb2_tools.py`, `scripts/build_tb2.py ... harness`,
  `results/tb2h/`). Waste 5.1% of actions; same-config AUROC 0.53 [0.50, 0.57]; ρ = −0.53 across
  configs; stop rule no better than a cap. Same model, different harness moves success by 13–19
  points with no consistent link to waste. Simple-Codex and Deep-Agents excluded (16–22% missing
  trajectories, mostly failures); 55 other submissions log bespoke formats. Spot-check found two
  converter bugs (wait expiry counted as timeout; NexAU error trailer), fixed and rerun.

- Wasted tokens (`scripts/wasted_tokens.py`, `results/wasted_tokens*.{json,csv}`): exact
  per-call counts on Terminal-Bench (6,578 runs), estimated from run totals elsewhere. About 12.2B
  of 156B tokens (7.8%) go directly to wasted actions: 7–11% on the common scaffolds, 2–4% for
  vendor CLIs, 3–11% on Terminal-Bench. The estimator matches exact counts on Terminal-Bench (per-run
  Spearman 0.99, pooled ratio 1.01–1.09). Upper bounds are loose (up to +27%). 14 SWE-bench
  Verified submissions without logged usage are lower bounds (hidden reasoning).

- Links to recent trajectory work (`scripts/trajectory_extras.py`, `results/extras/`,
  `docs/related_work.md`, 14 papers checked on arXiv):
  - Masking wasted outputs cuts peak context by 1–12% on average (oracle drop 2–16%), far below
    ACON's 26–54%.
  - Failed and solved attempts waste the same before the first edit; the gap appears late
    (SWE-rebench: 0 to +3.1 points over the run), so waste is a symptom, not a decisive early error.
  - Within-task attempt similarity does not predict pass@5. A cross-task (RAGEN-2-style) proxy is
    linked to resolve rate in 2 of 6 datasets (suggestive).

- Why the two literatures disagree (`scripts/control_levels.py`, `results/extras/control_levels.json`,
  `fig_control_levels.png`): waste-rate AUROC at four control levels for all eight datasets. Same
  task, any model 0.53–0.73; same model, any task 0.52–0.58; same model and task 0.48–0.53. Pooled
  studies measure "waste marks weak models"; controlled studies measure "waste marks a bad attempt".
- Replication 6, the Nebius OpenHands corpus used by the controlled studies (`src/drw/openhands.py`,
  `scripts/build_openhands.py`, `results/oh/`): 66,994 runs, 6,306 tasks, ~10.6 attempts each, one
  model. Waste 5.0% of actions; same-task AUROC 0.500 [0.489, 0.514]; exact repeats OR 1.26 per SD
  (real but weak); stop rule +0.25 pp of compute over a cap at 1% loss. Spot-check by Claude
  (`results/oh/label_audit.md`): 4 detectors 6/6, repeated_error 4/6. `data/oh_steps.parquet`
  (205 MB) is not committed; rebuild it with the reproduce block in REPORT.

- Positioning (`docs/positioning.md`, `scripts/agent_level.py`, `results/agent_level/`): new thesis
  "wasted effort is a property of the agent, not of the run". Config explains 0.29–0.80 of waste
  variance on SWE data and task 0.02–0.04, while pass/fail is the reverse (task 0.39–0.53). Waste is
  the same on hard and easy halves (SWE-rebench 7.7% vs 7.6% while resolve is 14% vs 76%). The claim
  is weaker on Terminal-Bench and vendor CLIs.

- Framing adopted, and its experiments run (`scripts/agent_experiments.py`, `results/agent_level/`):
  variance components with half-sample intervals, robust to outliers (rank-transformed waste,
  heavy-waster drop); within-config task share; the benchmark-factor test against 2611.07238
  (does not replicate on coding agents); 43 same-task agent-change pairs (72% move waste
  significantly; effort moves waste, down for Opus 4.8 and up for GPT-5.5). Terminal-Bench is the stated limit.

- 2026-12-17 review loop (all in `results/agent_level/`, logged in `docs/decisions.md`):
  - pooled within-(agent, task) AUROC over 7 datasets: v1 0.505 [0.494, 0.514], v2 0.515
    [0.504, 0.526]; 5 and 4 of 62 agents significant at p < 0.05 (~3 by chance)
    (`run_level_null.py`);
  - recall attenuation bound: a perfect-recall detector would reach at most 0.53–0.54, assuming
    misses at random; the 20 held-out misses are all within the detector families
    (`recall_ceiling.py`);
  - difficulty under v2 / high-precision rules: small but significant hard-task excess on 3–4
    datasets (≤0.3 SD of agent spread) → claim weakened to "barely follows" (`difficulty_v2.py`);
  - agent changes under v2: 29/43 pairs significant; upgrades and scaffold swaps robust, effort
    drops to 1/7 → effort demoted to weakest lever (`agent_changes_v2.py`);
  - paper: v2 columns in Table 4.1, three-panel Figure 1 (v1, v2, pass/fail), abstract and AV2/AV3
    updated, consistency pass (draft v2).
- 2026-12-17 main-track monitor tests (all pre-specified; `results/learned_monitor/`, `results/llm_judge/`):
  - N1 learned monitors (4 feature models): within-(agent, task) 0.495–0.503 at 10/20 steps; full-run
    excess is abnormal termination; positive control recovers a planted 0.536;
  - N1b order-aware monitors (sequence GBM, MLP, n-gram GBM, pairwise): 0.491–0.504 at 20 steps;
  - N2 LLM judge (450 SWE-rebench runs at step 20): within-pair 0.523 [0.453, 0.593] vs pooled 0.617.
  - N2b LLM judge on Terminal-Bench (360 runs at step 10): within-pair 0.517 [0.433, 0.604] vs pooled 0.816;
  - N3 not feasible here (no published per-run scores on repeated attempts; StopLoss needs a GPU);
  - N6 release in `release/` (labels for 124,691 runs, split, harness reproducing the pooled null).

## Headline
Paper claim: wasted effort is a property of the agent, not of the run (`docs/positioning.md`).
Waste is common (8–9% of actions, 5–8% of spend directly) and mostly a model trait (ρ = −0.84 across
28 SWE-rebench configs). Among a model's own 5 attempts at a task, waste does not predict which
one fails (AUROC 0.52 [0.50, 0.54]; early warning ≈ 0.50). Only format errors carry some
within-model signal. The waste stop rule's small gain over a step cap is between-task (the
within-task part is about 1 point, n.s.); skipping predicted-to-fail tasks before running saves
far more. The null holds for vendor agent CLIs too, which waste less, mostly in a few runaway
loops, and on a second benchmark family, Terminal-Bench 2.0 (AUROC 0.53 with Terminus-2 and with 11
other harnesses), where the stop rule does no better than a cap, and on the OpenHands corpus the
controlled studies used (0.500 over 67k runs). Across eight datasets the AUROC fades from 0.53–0.73
(same task) to 0.48–0.53 (same model and task), which reconciles the two literatures. The paper now goes the methods route: detector-triggered interventions, pre-registered in
`docs/methods_plan.md`, with code and scorer built and tested. It waits on a GPU.

- Landscape analysis (`docs/landscape_protocol.md`, `results/landscape/`): 849 → 203 → 31 papers;
  21 evaluate pooled, 5 within agent and task; none reports waste per agent.
- ICML 2026 award position papers analysed (`docs/icml_position_analysis.md`): title pattern,
  devices, evidence types.
- Reference-signal boundary (`scripts/reference_signal.py`): full-run same-task references beat a
  permutation null on 6 of 7 datasets; early prefixes and task-agnostic waste do not.

- Latent-scale pass/fail shares (`scripts/latent_passfail.py`): task 0.50–0.81, config 0.01–0.16;
  the waste vs pass/fail contrast holds. TB2 other-task placebo explained by wall-clock timeouts.

- Second label pass (`results/labelling_recheck/`): κ = 0.79 with the first; format errors and exact
  repeats ≥0.94 precision, timeouts 0.32, redundant views 0.66; recall 0.25–0.36. Headline holds,
  and is stronger, on the high-precision types only.

- v2 detectors (`results/labelling_v2/`): held-out precision 0.87–0.91 vs 0.79 for v1, recall about
  0.3 for both; headline holds under v2 (agent 0.18–0.75, task 0.01–0.06; within-group AUROC
  0.47–0.52). Paper has a related-work section (definitions table, for/against camps).

## Open / next
- Target: ICML main track (docs/venue_assessment.md). Evidence first, no formatting yet.
  Remaining: N4 human labels (needs annotators). N5 done (Experiment 1, negative); N3 StopLoss re-score running on the pod
  (need a GPU); N7 dollars deprioritised; public release of `release/` is the user's call.
- Human spot-check of both Claude label sets; if confirmed, adopt per-file redundancy and drop
  overflow in the main definition (conclusions unchanged either way).
- Experiment 1 (pilot + confirmatory intervention run) done on the office pod: results/exp1, results/exp1_sens; paper Section 4.6.
  Needs one ≥40 GB GPU with Docker and a Docker Hub login.
- Optional: the 55 Terminal-Bench submissions with bespoke logs (Mux, Forge, OpenCode, Droid, ...)
  each need their own parser; not planned.
- After Experiment 1: Experiment 2 (keep state on restart vs continue).

## 2026-12-18: brief, README and customer tool
- `docs/BRIEF.md`: project brief (existing approaches, what was done, results with benchmarks, customer usage, paper status, limitations).
- `README.md`: step-by-step commands for setup, the tool, and every experiment.
- `drw-waste` / `python -m drw.analyze`: waste reports for generic JSONL, mini-SWE-agent, Harbor ATIF and OpenHands runs. `tests/test_analyze.py` passes; `scripts/check_analyze.py` matches pipeline labels on 160/160 runs.
- N2b (Terminal-Bench LLM judge) done and written up.
- Still open: N4 human label audit (needs annotators). N5 done; N3 running on the pod (2026-12-23).
- GPU experiment (N5) ready for an offline multi-GPU machine: `scripts/offline_bundle.sh` (make/verify/load), `scripts/serve_replicas.sh` (one server per GPU group), multi-server runner with `--offline`, `scripts/monitor_experiment.py`. Runbook: docs/gpu_runbook.md, office section. Hardened for 12 GPUs (2026-12-19): run lock, server failover with benching, graceful drain on Ctrl-C, `runner.log`, result snapshots, request timeout; `scripts/monitor_gpus.py` (idle GPUs, dead/stalled/slow servers, canary answers, per-server outcomes, optional restart); `serve_replicas.sh restart <port>`. Steps: README section 4. Office machine known (2026-12-20): 8 x T4, 96 CPUs, 377 GB; plan is llama.cpp, 4 GPU-pair servers x 3 slots, weights from basemodels/openai_gpt-oss-20b converted once to GGUF (`scripts/prepare_gguf.sh`), llama-server built by `scripts/build_llamacpp.sh`. No Docker on the pod: tasks run through udocker (src/drw/sandbox.py), self-tested on start; Docker Hub may be blocked there (403), so `check` probes real downloads and finds company mirrors; mirror settings (PIP_INDEX_URL, CONDA_CHANNEL, IMAGE_MIRROR, CA_BUNDLE) are in office/config.env, logins in office/secrets.env. Task images are mirrored to GitHub releases by a workflow (pod default IMAGE_MIRROR=github:...); on the pod: `git pull`, `start.sh check`, `images` (110 of 110), `selftest`, `start`. Next: `bash office/start.sh check` and `selftest` on the pod, build the bundle with ENGINE=llamacpp SKIP=vllm,model, run `fit`, then the pilot.

## 2026-12-21: main run (runs/exp1) restarted with the parse-error fix
- At the stop: 265 of 990 jobs recorded; 27 attempts dropped by llama.cpp's "does not match the expected format" error, which the runner counted as server failures (and benched healthy servers, leaving 2 GPUs idle).
- Now that error is a format error inside the run (src/drw/parse_tolerant_model.py; rows carry parse_policy and n_server_parse_errors). Tasks part-done under the old rule are requeued whole on `start` (scripts/requeue_mixed_tasks.py, nothing deleted). Runner 8 tasks x 2 jobs. Design note: docs/decisions.md 2026-12-21.

## 2026-12-22: Experiment 1 finished (990/990)
- Pre-registered primaries: **no token saving** (intervene/control 1.027 [0.938, 1.125]); **non-inferiority not shown** (resolve 11.1% vs 11.9%, -0.8 pts [-4.0, +2.2]; margin -4). Full summary: results/exp1/summary.md.
- Mechanism: the interventions **increased** flagged waste (+4.2 steps/run). Withholding output (exact-repeat pointer, redundant-view trimming) made the same waste follow more often (0.24 vs 0.14; 0.67 vs 0.32); the additive repeated-error nudge reduced it (0.11 vs 0.16). Exploratory: costs rise on low-waste tasks (x1.32) and fall on high-waste tasks (x0.87).
- Fits the paper's claim: waste is an agent trait that run-level output editing does not remove; editing what the agent sees backfires unless it only adds information.
- Sensitivity rerun done (results/exp1_sens). Next on the pod: N3 StopLoss re-score (docs/n3_stoploss_plan.md; release n3-stoploss-v1 built and validated; `bash office/start.sh n3`). Then Experiment 2 (design to be fixed first; Experiment 1 argues for additive messages only).
- Sensitivity rerun done (results/exp1_sens/summary.md): no token saving holds in every dataset; resolve rate non-inferior once dropped runs are replaced (A -0.2 [-3.6, +3.0], B +0.4 [-2.6, +3.6]) but not in the primary, so not claimed (pre-specified robustness rule); waste increase holds (+4.1 to +4.7). Experiment 1 is complete.
- 2026-12-23: plan to go beyond the concurrent within-task nulls fixed (docs/novelty_plan.md): E1b (120b replication, ready: `bash office/start.sh start exp1b` after N3), E3 branching (code next), E4 assigned agents (ready: e4_20b_low, e4_20b_high, e4_gemma). Experiment 2 dropped.
- 2026-12-23: N3 done: StopLoss does not transfer (pooled 0.52-0.54); recorded per the pre-registered rule. Positive control on its own training windows queued (`bash office/start.sh n3-control`).
- 2026-12-23: N3 positive control: AUROC 0.865 on StopLoss's own training windows; N3's null is domain shift. Next on the pod: `bash office/start.sh start exp1b`.
- 2026-12-24: E1b main run going (131/990, ~13 jobs/h, ETA ~2.7 days) after the serving fix (6 jobs on 6 slots, host prompt cache). 120b format exits ~34%, all model-side (0 server parse errors).
- 2026-12-24: paper retargeted to the application-driven track: docs/application_track_plan.md (inventory of every result and its new place; analyses A1-A5; outline of docs/paper/draft_app.md). The position draft stays as is. Next (no GPU): A1, A2, E3 code.
- 2026-12-24: A6 on Experiment 1 (results/app_live/): live waste 11.7% of tokens; interventions +95k wasted tokens/run; token-count gap (format-error calls, 4.7% of tokens) does not change the primary (1.025 vs 1.027). Live within-task AUROC 0.61/0.63 on 28 tasks, against the leaderboard null: post-hoc check (submitted runs only, no format errors) queued on the pod.
- 2026-12-24: post-hoc check: the live excess is format errors (format-flag rate 0.70); other waste on submitted runs 0.500. Paper will state format errors as the exception to the run-level null.
- 2026-12-24: E3 code done and tested (src/drw/branching.py, scripts/e3_plan.py, run_branches.py, analyze_e3.py; campaigns e3_20b, e3_120b; 21 tests pass; real-sandbox smoke test of replay + continuation; start.sh harness test incl. the copy-to-pod-2 bundle). Next on the pods: e3_20b on pod 2 (bundle from pod 1), then E4; e3_120b on pod 1 after exp1b.
- 2026-12-24: pod 2 (same hardware, 8 x T4) set up: Python packages need `PIP_INDEX_URL` (the company package mirror, with login) in office/secrets.env; task images from this repo's releases; new `bash office/start.sh pull` downloads all task images.
- 2026-12-24: E1b at 267/990 (22 jobs/h, ETA ~33 h): resolve 0.079, format exits 35% (model-side, both arms alike). Continues unchanged (decisions.md).
- 2026-12-24: e3_20b running on pod 2: plan 28 mixed groups, 1,544 branch jobs (projected 1.4 days), ~60 jobs/h. Replay fidelity: at 399 jobs strict faithful 215; all mismatches are output-only (same return codes), mostly `grep -R ... | head` / `find` listing in disk order (source runs recorded on pod 1). Added (labelled post hoc, before any outcome was looked at): a 'state-faithful' row set (mismatches only in read-only commands; 114 of 184 unfaithful so far, 8 not, 62 old rows unknown), full mismatch logging (runner restarted at 180 jobs), and scripts/e3_replay_check.py (model-free replay of unknown prefixes, with an agreement check), run by start.sh before the analysis. The strict set stays the main analysis. scripts/e3_fidelity.py prints the diagnostics.
- Next: e3_20b finishes (~2026-12-25): `git pull; rm runs/office/state/e3_20b/analysis.done; bash office/start.sh start e3_20b` (replay check + analysis), then E4 cells on pod 2; E1b finishes on pod 1, then e3_120b there. No GPU: A1, A2, E1b-vs-E1 and E4 analysis scripts, docs/paper/draft_app.md.
- 2026-12-26: **e3_20b done** (1,544 jobs, 386 prefixes; results/e3_20b/). Pre-registered reading: reversal case. Oracle A*_k 0.62-0.64 at k = 5, 0.71-0.74 at 20, 0.77-0.79 at 40 (strict k = 40: 0.64 on 26 prefixes); F_k rises with k; waste-rate AUROC 0.41-0.59 and waste OR ~1 in every row set. The outcome is partly decided by the prefix, but waste is not the signal. Paper framing: 'waste is the wrong signal', not 'no monitor could work'. Next: M1 on the same prefixes (feature port), E4 cells on pod 2, e3_120b after E1b.
- 2026-12-26: E4 20b low done on pod 2 (results/e4/, results/app_live/e4_20b_low/; interim with Experiment 1 as the medium cell). Low effort: resolve 1.4%, format exits 58%, waste 0.23 (medium 0.12); waste agent share 0.30 > task 0.11, pass/fail task 0.27 > agent 0.04 (predictions hold). Within-task: only through format errors (without them 0.46-0.54, 6 mixed tasks). scripts/analyze_e4.py written before these numbers were read. Next on pod 2: e4_20b_high, then e4_gemma.
