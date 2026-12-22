# N3: re-scoring a published early-failure monitor (StopLoss) within (agent, task)

Fixed 2026-12-22, before any score is seen. Changes after this date go to docs/decisions.md.

## Question

StopLoss (arXiv 2610.25525) is a trained 7B monitor that reads a coding-agent run at checks
k = 5, 8, 11, ... and outputs the probability that the run will fail. It is evaluated on pooled
runs. Our claim is that such signals separate agents and tasks, not runs: among one agent's
parallel attempts at one task, they should be near chance. Does that hold for StopLoss?

## Data

- Our 15,388 SWE-rebench leaderboard runs (python_spring2026, common scaffold swelike-py):
  28 agent configurations x 110 tasks x about 5 runs, with resolved labels (data/rebench_runs.parquet).
- Overlap with StopLoss's training data (`TIGER-Lab/StopLoss-Training-Data`, train.jsonl):
  no task in common; 35 of our 79 repositories appear there. All results are repeated without
  those repositories.

## Monitor and scoring

- The released monitor: `TIGER-Lab/StopLoss-Qwen2.5-7B-Instruct` (LoRA, seed 0) on
  `Qwen/Qwen2.5-7B-Instruct`, both pinned (scripts/n3_build_windows.py). The paper reports
  5-seed ensembles; only seed 0 is released, so this is a single-seed test.
- Windows: StopLoss's own code (stoploss/windows.py and sequence.py at commit c131d69): step count
  plus the three most recent (action, observation) pairs, 700 / 900 characters, 1,600-token
  budget with middle omission, Qwen chat template. Our reader maps one tool call to one pair.
- Checks: k = 5, 11, 20, 32, 50 (all on StopLoss's grid); a run enters at k if it has at least k
  tool calls.
- Score: softmax over the next-token logits of the first tokens of CONTINUE, DELIVER, ABORT, read
  at ABORT, exactly as stoploss/score.py. Computed with llama.cpp (b13546) on the office T4 GPUs:
  base as GGUF Q8_0, adapter as GGUF F16, the ratio of full-vocabulary probabilities of the three
  tokens (scripts/n3_score.py). Validation on a sample on GitHub's CPU machine: Q8_0 vs F16 score
  differences, adapter on vs off, prompt token counts against the tokenizer
  (release validation.json); on the pod, adapter on vs off on 500 windows.

## Outcomes and analysis (fixed)

AUROC for failure at each k, at four levels (release/eval_within.py): pooled, same task, same
agent, same agent and task (the protocol). 95% task-cluster bootstrap intervals, 2,000
replicates, seed 0. Repeated without the training repositories.

## Predictions and how results are read

1. StopLoss transfers to these runs: pooled AUROC above 0.55 at most checks.
2. The same-agent-and-task AUROC is lower than the pooled AUROC at every check, and below 0.55.

Reading:
- If the pooled AUROC is below 0.55 at every check, the monitor does not transfer to this
  scaffold; the within-group result is then uninformative and is reported as a failure to
  transfer, not as support for our claim.
- If prediction 1 holds and the same-agent-and-task interval includes 0.5 (or its estimate is
  below 0.55), the result supports the claim: the monitor's signal is between agents and tasks.
- If the lower bound of the same-agent-and-task interval is above 0.55 at any check, a trained
  monitor does carry within-run signal here; this is reported prominently and the paper's claim
  is narrowed accordingly.

## Known differences from the paper's setting

- Scaffold: StopLoss was trained on Terminus-2 runs (tmux keystrokes, Analysis/Plan messages);
  ours use mini-SWE-agent-style tools. The transfer check above handles this.
- Single seed instead of an ensemble; Q8_0 base weights instead of BF16 (validated against F16).
- We report AUROC at fixed checks, not the paper's tier AUC or stopping replay, because the
  question is about ranking within (agent, task).

## Pipeline

1. `.github/workflows/n3-stoploss.yml` (GitHub machines): windows, GGUF conversion, CPU validation,
   release `n3-stoploss-v1`.
2. Pod: `bash office/start.sh n3` downloads the release, swaps the gpt-oss servers for 8 StopLoss
   servers (one per T4), scores every window (resumable), runs the adapter check and
   `scripts/n3_eval.py`, and writes results/n3/summary.md.
