# Related work (rebuilt notes)

The Day 1 literature file was lost along with the earlier cloud machine. These notes are rebuilt
from the hand-off summary. Each item was checked **from its arXiv abstract only**, in that earlier
session. Re-verify against full texts before citing anything.

## Early failure prediction for agents (idea #1)
- arXiv 2610.05572, 2610.35971: early monitors of agent runs. The reported same-task AUROC is near
  chance (~0.50). Earlier pooled results look strong mostly because they pick up task difficulty and
  model strength.
- Across the papers checked, early stopping only pays off at within-task AUROC of about 0.84–0.93.
- Takeaway for us: any failure predictor has to be evaluated *within task* (same task, different
  runs). We do that in `scripts/analyze.py` (`same_task_auroc`).

## Token cost and wasted effort (idea #8)
- AgentDiet, arXiv 2509.23586: removes useless or redundant content from agent trajectories to cut
  tokens. It's the closest prior work on "waste", but it's about trimming context, not measuring
  wasted *actions* or linking them to failure.
- arXiv 2604.22750: an empirical study of token consumption in coding agents.
- arXiv 2607.01641: static analysis for infinite loops in agent workflows.

## Gap we target
No large-scale, model-by-model measurement of wasted *actions* (repeats, redundant reads, repeated
errors, format failures) and their dollar cost on a fixed scaffold, tested under the same-task
protocol. This gap is unconfirmed: it rests only on the searches run so far. The literature search
should be re-run before writing.
