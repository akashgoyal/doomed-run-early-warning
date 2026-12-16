"""Convert OpenHands (v0.54) trajectories from nebius/SWE-rebench-openhands-trajectories into the step
dicts drw.waste.label_run expects. This is the corpus the two concurrent failure-prediction papers
used (arXiv 2610.05572, 2610.35971), so running our detectors on it compares like with like.

One step per tool call:

execute_bash        cmd = the command. Exit code from "[Command finished with exit code N]" or
                    "[The command completed with exit code N.]". OpenHands' footer lines (exit code,
                    working directory, Python interpreter) are stripped from the output.
                    `is_input` calls (keys sent to a running process) become `@input <keys>`, kind other.
str_replace_editor  view -> kind view (`@view path [range]`); create / str_replace / insert /
                    undo_edit -> kind edit (output cut to 200 chars). "ERROR:" -> failed (rc 1).
think, task_tracker kind other; think has no command (never a repeat).
finish              COMPLETE_TASK_AND_SUBMIT.
format_error        the call was rejected: an invalid or missing parameter, an unrecognized command
                    (but not "No replacement was performed", which is an edit that failed), or an
                    assistant reply with no tool call at all (OpenHands answers it with "Please
                    continue working on the task").
timeout             a command that hit OpenHands' soft timeout ("no new output after N seconds") and
                    was then killed with C-c / C-z / C-d, with only empty waits in between; the launch
                    and the waits are flagged (as for Terminus-2, src/drw/tb2.py).
too_long            "<response clipped>" or OpenHands' "Observation truncated" notice.
"""
from __future__ import annotations

import json
import re

EXIT_RES = [re.compile(r"\[Command finished with exit code (-?\d+)\]"),
            re.compile(r"\[The command completed with exit code (-?\d+)\.\]")]
FOOTER_RE = re.compile(r"^\[(Command finished with exit code -?\d+|The command completed with exit code -?\d+\.|"
                       r"Current working directory: [^\]]*|Python interpreter: [^\]]*)\]\s*$", re.M)
SOFT_TIMEOUT_RE = re.compile(r"\[The command has no new output after \d+ seconds")
REJECT_RE = re.compile(r"^ERROR:\s*\n?\s*(Invalid `\w+` parameter(?!.*No replacement was performed)|"
                       r"Parameter `\w+` is required|Unrecognized command|.*is not a valid)", re.S)
TRUNC_RE = re.compile(r"<response clipped>|Observation truncated")
KILL_KEYS = {"C-c", "C-z", "C-d"}
CONTINUE_RE = re.compile(r"^Please continue working on the task")
EDIT_CMDS = {"create", "str_replace", "insert", "undo_edit"}


def _rc(content: str) -> int | None:
    for r in EXIT_RES:
        m = r.search(content)
        if m:
            return int(m.group(1))
    return None


def _args(tc) -> dict:
    a = (tc.get("function") or {}).get("arguments")
    if isinstance(a, dict):
        return a
    try:
        return json.loads(a or "{}")
    except (TypeError, ValueError):
        return {"raw": str(a)}


def steps_from_openhands(messages: list[dict]) -> list[dict]:
    steps: list[dict] = []
    ctx = 0
    results = {m.get("tool_call_id"): (m.get("content") or "") for m in messages if m.get("role") == "tool"}
    pending: list[int] = []  # steps of a command still running after a soft timeout
    for i, m in enumerate(messages):
        role = m.get("role")
        content = m.get("content") or ""
        if role in ("system", "user"):
            ctx += len(content)
            continue
        if role == "tool":
            continue  # counted with its call below
        tcs = m.get("tool_calls") or []
        thought = len(content)
        if not tcs:
            nxt = messages[i + 1] if i + 1 < len(messages) else None
            fmt = bool(nxt and nxt.get("role") == "user" and CONTINUE_RE.search(nxt.get("content") or ""))
            if fmt:
                steps.append(dict(cmd=None, kind_hint="none", obs="", obs_chars=0, thought_chars=thought, prompt_chars=ctx,
                                  returncode=None, format_error=True, timeout=False, too_long=False, is_last=False))
            ctx += thought
            continue
        for j, tc in enumerate(tcs):
            fn = (tc.get("function") or {}).get("name") or "?"
            a = _args(tc)
            raw = results.get(tc.get("id"), "")
            argl = len(json.dumps(a, default=str))
            tchars = (thought if j == 0 else 0) + argl
            fmt = bool(REJECT_RE.search(raw[:400]))
            too_long = bool(TRUNC_RE.search(raw))
            timeout = False
            if fn == "execute_bash":
                keys = str(a.get("command", ""))
                rc = _rc(raw)
                obs = FOOTER_RE.sub("", raw).strip()
                if str(a.get("is_input", "false")).lower() == "true":
                    cmd, kind = (f"@input {keys}" if keys.strip() else None), "other"
                    if keys.strip() in KILL_KEYS:
                        for p in pending:
                            steps[p]["timeout"] = True
                        pending = []
                    elif not keys.strip() and pending:
                        pending.append(len(steps))  # an empty wait on the running command
                    elif keys.strip() and pending:
                        pending = []  # typed something else into the process: not a kill
                else:
                    cmd, kind = keys, None
                    pending = []
                if SOFT_TIMEOUT_RE.search(raw) and len(steps) not in pending:
                    pending.append(len(steps))
                elif rc is not None and kind is None:
                    pending = []
                if rc is None and not SOFT_TIMEOUT_RE.search(raw):
                    rc = 1 if fmt else 0
                if rc == -1 and SOFT_TIMEOUT_RE.search(raw):
                    rc = None  # still running: no outcome yet
            elif fn == "str_replace_editor":
                sub = a.get("command")
                path = a.get("path", "")
                err = raw.lstrip().startswith("ERROR:")
                rc = 1 if err else 0
                obs = raw
                if sub == "view":
                    vr = a.get("view_range")
                    cmd, kind = f"@view {path}" + (f" {vr}" if vr else ""), "view"
                elif sub in EDIT_CMDS:
                    rest = {k: v for k, v in a.items() if k not in ("command", "path")}
                    cmd, kind = f"@{sub} {path} " + json.dumps(rest, sort_keys=True, default=str), "edit"
                    obs = obs[:200]
                else:
                    cmd, kind = f"@editor {json.dumps(a, sort_keys=True, default=str)}", "other"
            elif fn == "finish":
                cmd, kind, rc, obs = "COMPLETE_TASK_AND_SUBMIT", "submit", None, raw
            elif fn == "think":
                cmd, kind, rc, obs = None, "other", None, ""
            else:  # task_tracker and anything else
                cmd, kind, rc, obs = f"@{fn} {json.dumps(a, sort_keys=True, default=str)}", "other", 0, raw
            steps.append(dict(cmd=cmd, kind_hint=kind, obs=obs if not fmt else raw[:300], obs_chars=len(raw),
                              thought_chars=tchars, prompt_chars=ctx, returncode=None if fmt else rc,
                              format_error=fmt, timeout=timeout, too_long=too_long, is_last=False))
            ctx += tchars + len(raw)
    if steps:
        steps[-1]["is_last"] = True
    return steps
