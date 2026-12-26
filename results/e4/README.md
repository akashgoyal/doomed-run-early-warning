# E4 reading so far (2026-12-26; interim, 2 of 5 cells)

- **Low effort breaks gpt-oss-20b in this scaffold.** Resolve 1.4% (medium 11.9%), 58% of runs end
  in repeated format errors (medium 24%), waste rate 0.23 (medium 0.12), runs 3x shorter and ~9x
  cheaper in tokens. Low -> medium: waste -11.4 pts [-12.9, -10.1], resolve +10.5 pts [+6.9, +14.3].
- **Variance shares (two cells only, so driven by one large shift):** waste: agent 0.30 > task
  0.11; pass/fail: task 0.27 > agent 0.04. Both predictions hold. The third prediction (effort moves
  waste less than a model change) needs the 120b or Gemma cell.
- **Within (agent, task), low effort (results/app_live/e4_20b_low):** waste-rate AUROC 0.85, but on
  6 mixed tasks and entirely through format errors (format-flag rate 0.81; waste without format
  errors 0.46 [0.19, 0.79]; submitted runs without format errors 0.54). Same pattern as Experiment 1:
  format errors are the explicit exception (failure by construction); other waste is at chance.
  Wasted tokens 22% of all tokens (format-error calls 16%).
- Caveat: low effort gives so few solved runs that its within-task numbers rest on 5-6 tasks.
