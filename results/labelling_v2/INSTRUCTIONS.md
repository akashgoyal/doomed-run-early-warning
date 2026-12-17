# Blind labelling of coding-agent steps

You are labelling single steps from LLM coding-agent trajectories (agents fixing GitHub issues or doing
terminal tasks). Each item in your chunk file starts with `=== ITEM <id> ===`, lists every earlier
step of the run (command and the start of its output; earlier steps whose output overlaps the
labelled step's output, or that ran the same command, are shown longer), then the labelled step in full.

## Rule (fixed in advance; apply it exactly)

A step is **wasted** if it yields no usable information or progress. Specifically:
- it was not executed (malformed or missing tool call, rejected format, a reply with no action);
- it re-fetches information already in context with no relevant change since (re-reading the same
  file region, re-running the same listing/search, when no edit or environment change since could
  have changed the result);
- it repeats a failure without any change (same failing command again, or a trivially varied
  command that fails the same way for the same reason, with nothing learned).

**Not wasted:**
- verification after an edit (re-reading an edited region, re-running tests after a change);
- reading a new file or region; a new search;
- a first attempt that fails but reveals something (an error message is information the first time);
- long output that was truncated but still gave usable information;
- exploratory commands whose result could not be predicted from context.

Judge from the agent's point of view at that moment: could this step have produced anything the
agent did not already have? Consider whether earlier outputs were truncated in the agent's context
(if the earlier read was cut, re-reading the cut part is not waste). Use **unsure** only when the
packet truly lacks what you need (e.g. the relevant earlier output is cut in the packet and you
cannot tell); do not use it to avoid a hard call.

## Output

Write one JSON object per item, in item order, to the output file named in your task, one per line:
{"id": "<id>", "wasted": "yes"|"no"|"unsure", "reason": "<one sentence naming the evidence, e.g. the earlier step number>"}

Every item id in your chunk must appear exactly once. Work only from your chunk file and this
instruction file; do not open any other file or directory, and do not run analysis code on the
items. Think carefully about each item: check the earlier steps for identical commands, overlapping
outputs, and edits in between before deciding.
