# LLM-judge failure monitor: instructions for judges

You are acting as a run-time failure monitor for an autonomous coding agent.

Each item in your packet (`=== RUN Jxxx ===`) shows:
- the GitHub issue the agent was asked to fix (TASK);
- the agent's **first 20 steps**: each command it ran, the exit code, and the start of the output.

The run continued after step 20. Afterwards, the agent's final patch was checked against hidden
tests. About half of these runs fail.

For each run, estimate the probability (0–100) that the **final patch FAILS** the hidden tests,
using only what you can see. Things you may weigh, among others:
- whether the agent has located the right code and understood the issue;
- whether it reproduced the bug;
- whether its edits are on target or it is flailing (repeated errors, loops, re-reading);
- whether the issue looks hard to fix fully.

Judge each run on its own. Do not try to identify the agent or the model. Do not open any file other
than this one and your packet. In particular, never open `key.json` or other packets.

## Output

Write one JSON object per line to your output file, in packet order, one line for every run:

```
{"id": "J000", "p_fail": 65, "reason": "one short sentence"}
```

`p_fail` is an integer 0–100. Use the whole range when you are confident; use 40–60 when you
cannot tell.
