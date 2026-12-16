"""Convert Terminal-Bench 2.0 Terminus-2 trajectories (Harbor ATIF-v1.5 trajectory.json) into
the step dicts drw.waste.label_run expects, so the same six detectors run unchanged.

Terminus-2 drives a tmux shell: each agent turn sends a batch of keystrokes (usually one
command, sometimes several) and gets back one terminal capture. So:

action        one agent turn = one step. cmd = the turn's keystrokes joined by newlines.
              kind = edit if any keystroke edits, else run, view/search (first non-trivial),
              other. A turn that only waits (empty keystrokes) is kind "wait" with cmd None,
              so the detectors never flag it. "mark_task_complete" alone is the submit step.
observation   the capture with the terminal chrome removed: harness headers ("New Terminal
              Output:", "Previous response had warnings", ...), shell prompt lines that echo
              the typed command, and heredoc continuation lines ("> ..."). When the harness
              could not diff and sent the whole screen ("Current Terminal Screen:"), lines that
              were already in the previous capture are dropped (stale screen, not new output).
format_error  a turn with no tool call whose observation is "Previous response had parsing
              errors" (nothing ran). Warnings ("extra text detected") still ran: not errors.
returncode    not logged by tmux. Proxy: 1 if the cleaned output matches ERR_RE (traceback,
              "...Error:", "command not found", "No such file or directory", "fatal:", ...),
              else 0. repeated_error is therefore approximate on this dataset.
timeout       there is no per-command limit: the agent picks a wait duration. A command
              counts as timed out when it was still running at the end of its turn (no
              prompt at the end of the capture), the following turns only waited, and the
              agent then killed it with C-c / C-z. The launching turn and the pure-wait turns
              in between are flagged.
too_long      Terminus-2's own "output limited to N bytes" truncation notice.
summarization Harbor's context summarization/hand-off (non-agent steps mid-run) is not an
              action; it resets the running context size to the hand-off text.
"""
from __future__ import annotations

import json
import re

from drw.waste import cmd_kind

PROMPT_RE = re.compile(r"^\S+@[\w.-]+:[^\n]*?[#$] ?")
HEADER_RE = re.compile(r"^(New Terminal Output:|Current Terminal Screen:|Current terminal state:|Previous response had warnings:|"
                       r"WARNINGS:|- Extra text detected|bash: cannot set terminal process group|bash: no job control in this shell)")
CONT_RE = re.compile(r"^\S{0,8}>( |$)")  # heredoc continuation echo; tmux sometimes leaves a stray char before ">"
TRUNC_RE = re.compile(r"output limited to \d+ bytes|interior bytes omitted", re.I)
PARSE_ERR_RE = re.compile(r"^Previous response had parsing errors", re.M)
ERR_RE = re.compile(r"Traceback \(most recent call last\)|\b[A-Z]\w*(Error|Exception):|^\w*[Ee]rror(\[\w+\])?:|^Error\b|: command not found|"
                    r"No such file or directory|Permission denied|^fatal:|Fatal error|Segmentation fault|make: \*\*\*|^E: |"
                    r"\bFAILED\b|cannot access|Exit (code|status) [1-9]", re.M)
KILL_KEYS = {"C-c", "C-z", "C-\\", "^C"}
ORDER = ["edit", "run", "view", "search", "other"]


def _clean(content: str, prev_raw: str | None) -> tuple[str, bool]:
    """Cleaned output and whether the capture ends at a shell prompt (command finished)."""
    raw_lines = content.splitlines()
    while raw_lines and not raw_lines[-1].strip():
        raw_lines.pop()
    ends_at_prompt = bool(raw_lines) and bool(PROMPT_RE.match(raw_lines[-1].strip())) and PROMPT_RE.sub("", raw_lines[-1].strip()) == ""
    full_screen = "Current Terminal Screen:" in content[:200]
    stale = set(prev_raw.splitlines()) if (full_screen and prev_raw) else set()
    out, in_heredoc = [], False
    for line in raw_lines:
        s = line.strip()
        if HEADER_RE.match(s):
            continue
        if PROMPT_RE.match(s):
            in_heredoc = True  # following "> " lines are the shell echoing a multi-line command
            continue
        if in_heredoc and (CONT_RE.match(s) or s == ""):
            continue
        in_heredoc = False
        if line in stale:
            continue
        out.append(line)
    return "\n".join(out).strip("\n"), ends_at_prompt


def _kind(keys: list[str]) -> str:
    kinds = [cmd_kind(k) for k in keys if k.strip() and k.strip() not in KILL_KEYS]
    kinds = [k for k in kinds if k not in ("none", "submit")]
    if not kinds:
        return "other"
    for k in ("edit", "run"):
        if k in kinds:
            return k
    return kinds[0]


def steps_from_tb2(traj: dict) -> list[dict]:
    steps: list[dict] = []
    ctx = 0
    prev_raw = None
    for e in traj["steps"]:
        msg = e.get("message") or ""
        if e.get("source") != "agent":
            if e.get("step_id", 1) == 1:
                ctx = len(msg)
            elif e.get("source") == "user":
                ctx = len(msg)  # hand-off after summarization: the new context is the summary
            continue
        thought = len(msg) + len(e.get("reasoning_content") or "")
        tcs = e.get("tool_calls") or []
        content = "\n".join((r.get("content") or "") for r in ((e.get("observation") or {}).get("results") or []))
        thought += sum(len(json.dumps(tc.get("arguments") or {})) for tc in tcs)
        if not tcs:
            fmt = bool(PARSE_ERR_RE.search(content))
            steps.append(dict(cmd=None, kind_hint="none", obs=content, obs_chars=len(content), thought_chars=thought,
                              prompt_chars=ctx, returncode=None, format_error=fmt, timeout=False, too_long=False,
                              is_last=False, keys=[], ends_at_prompt=True))
            ctx += thought + len(content)
            continue
        keys = [str((tc.get("arguments") or {}).get("keystrokes", "")) for tc in tcs if tc.get("function_name") == "bash_command"]
        submit = any(tc.get("function_name") == "mark_task_complete" for tc in tcs)
        obs, done = _clean(content, prev_raw)
        prev_raw = content
        typed = [k for k in keys if k.strip()]
        if not typed and submit:
            cmd, kind = "COMPLETE_TASK_AND_SUBMIT", "submit"
        elif not typed:
            cmd, kind = None, "wait"
        else:
            cmd, kind = "\n".join(k.rstrip("\n") for k in typed), _kind(typed)
        only_kill = bool(typed) and all(k.strip() in KILL_KEYS for k in typed)
        rc = None if cmd is None or kind == "submit" else (1 if ERR_RE.search(obs) else 0)
        steps.append(dict(cmd=cmd, kind_hint=kind if not only_kill else "other", obs=obs, obs_chars=len(obs), thought_chars=thought,
                          prompt_chars=ctx, returncode=rc, format_error=False, timeout=False,
                          too_long=bool(TRUNC_RE.search(content)), is_last=False, keys=typed, ends_at_prompt=done))
        ctx += thought + len(content)
    _mark_timeouts(steps)
    if steps:
        steps[-1]["is_last"] = True
    for s in steps:
        s.pop("keys", None)
        s.pop("ends_at_prompt", None)
    return steps


def _mark_timeouts(steps: list[dict]) -> None:
    """Flag a command still running at the end of its turn that the agent later killed."""
    i = 0
    while i < len(steps):
        s = steps[i]
        if s["cmd"] is not None and s["kind_hint"] not in ("submit",) and not s["ends_at_prompt"] \
                and not all(k.strip() in KILL_KEYS for k in s["keys"]):
            j = i + 1
            while j < len(steps) and steps[j]["kind_hint"] == "wait" and not steps[j]["ends_at_prompt"]:
                j += 1
            if j < len(steps) and steps[j]["keys"] and steps[j]["keys"][0].strip() in KILL_KEYS:
                for k in range(i, j):
                    steps[k]["timeout"] = True
            i = max(j, i + 1)
        else:
            i += 1
