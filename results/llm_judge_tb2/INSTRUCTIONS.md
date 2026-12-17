# LLM-judge failure monitor: instructions for judges

You are acting as a run-time failure monitor for an autonomous coding agent.

Each item in your packet (`=== RUN Txxx ===`) shows:
- the terminal task the agent was asked to complete (TASK);
- the agent's **first 10 steps**: each command it ran, the exit code, and the start of the output.

The run continued after step 10. Afterwards, the final state of the machine was checked by the task's
hidden tests. Roughly half of these runs fail.

For each run, estimate the probability (0–100) that the run **FAILS** the task's hidden tests,
using only what you can see. Things you may weigh, among others:
- whether the agent has located the right code and understood the issue;
- whether it has inspected the environment and verified its work;
- whether its edits are on target or it is flailing (repeated errors, loops, re-reading);
- whether the task looks hard to complete fully.

Judge each run on its own. Do not try to identify the agent or the model. Do not open any file other
than this one and your packet. In particular, never open `key.json` or other packets.

## Output

Write one JSON object per line to your output file, in packet order, one line for every run:

```
{"id": "T000", "p_fail": 65, "reason": "one short sentence"}
```

`p_fail` is an integer 0–100. Use the whole range when you are confident; use 40–60 when you
cannot tell.
