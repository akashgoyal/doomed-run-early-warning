# Notes for Claude Code

Project: wasted effort in LLM coding-agent runs. Paper claim: waste is a property of the agent, not
of the run; monitors are at chance within (agent, task). Overview: docs/BRIEF.md. State: docs/STATUS.md.

**On the office pod (or the office machine looking at pod results), read docs/OFFICE_HANDOFF.md first.**
It says what is running, how to check it, how to analyse it, and what to send back.

Rules that hold everywhere:
- Designs and analyses are fixed before results are seen (docs/methods_plan.md, docs/decisions.md).
  Do not change an analysis after seeing results; never tune on the test split. If something looks
  wrong, write it down and report it instead of changing it.
- Log every decision in docs/decisions.md as `date | decision | why`; keep docs/STATUS.md current.
- Fixed seeds, pinned versions (uv.lock). Commit after each step where git push works.
- No customer data without the user's approval. No secrets in git (logins: office/secrets.env).
- Keep the user's personal details out of anything sent to outside services.
