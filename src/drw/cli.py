"""Convert SWE-rebench trajectories from agentic CLIs (Claude Code, Codex, Cursor, Junie) into
the step dicts drw.waste.label_run expects, so the same detectors run with as few changes as
possible.

One step per executed action. What maps to what, per CLI:

format_error ("rejected call": the tool layer refused the call, so nothing ran)
  claude-code  result content starts with <tool_use_error> (e.g. Edit before Read, string not
               found, blocked command)
  cursor       result content is {"error": ...} (e.g. glob too broad, string not found)
  codex        none: it has a single shell tool, so it has no such category
  junie        not observable

timeout
  claude-code  Bash exit code 124/137/143, or the harness message "Command timed out after"
  codex        exit code 124
  cursor       shell command aborted (SHELL_BACKGROUND_REASON_TIMEOUT only means the shell stopped
               waiting and left the command running in the background: not a timeout)
  junie        step summary says the command exceeded the time limit

output_overflow (only what the agent itself saw cut; dataset-side `size_limit` omissions are not
counted, and their content is treated as unknown)
  claude-code  "exceeds maximum allowed tokens" (Read refused), "[N characters truncated]" notices
  cursor       grep/glob results with clientTruncated / ripgrepTruncated
  codex/junie  not observable

edits: claude-code Edit/Write/MultiEdit/NotebookEdit; cursor edit/delete; codex file_change
events (patches applied by the CLI, they have no tool_call) plus shell commands that write
files; junie "Edited ..." steps.

Junie logs only a summary per step, not raw output. Its "Opened file" steps are represented by
synthetic lines "<path>:<line>" for the range shown, so that re-opening lines already shown since
the last edit counts as redundant_view. Exit codes are not logged, so repeated_error never fires
for Junie.
"""
from __future__ import annotations

import json
import re

from drw.waste import cmd_kind

CC_EDIT = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
CC_VIEW = {"Read"}
CC_SEARCH = {"Grep", "Glob", "LS"}
CUR_EDIT = {"edit", "delete"}
CUR_VIEW = {"read"}
CUR_SEARCH = {"grep", "glob"}
CC_TRUNC_RE = re.compile(r"exceeds maximum allowed tokens|\[\d+ (characters|lines) truncated\]|Output too large", re.I)
CC_EXIT_RE = re.compile(r"^Exit code (\d+)\n?")
TIMEOUT_TXT_RE = re.compile(r"^(?:Exit code \d+\s*)?Command timed out after|exceeded the \d+-second time limit")
BASH_LC_RE = re.compile(r"""^/bin/(?:ba)?sh -lc (['"])(.*)\1$""", re.S)
JUNIE_RANGE_RE = re.compile(r"^(\S+)\s*\[(\d+)\s*[-—–]\s*(\d+)\]")


def _s(x):
    return x if isinstance(x, str) else ("" if x is None else json.dumps(x))


def _step(cmd, kind, obs, rc, thought, ctx, fmt=False, timeout=False, too_long=False, obs_chars=None):
    return dict(cmd=cmd, kind_hint=kind, obs=obs or "", obs_chars=len(obs or "") if obs_chars is None else obs_chars,
                thought_chars=thought, prompt_chars=ctx, returncode=None if fmt else rc, format_error=fmt,
                timeout=timeout, too_long=too_long, is_last=False)


def _tool_cmd(tool, inp):
    """Stable command string for a non-shell tool call (used by exact_repeat)."""
    inp = {k: v for k, v in (inp or {}).items() if k not in ("toolCallId", "description", "streamContent")}
    return f"@{tool} " + json.dumps(inp, sort_keys=True)[:400]


def _cc(tool, inp, r):
    """Claude Code: returns (cmd, kind, obs, rc, fmt, timeout, too_long)."""
    content = _s(r.get("content"))
    omitted = bool(r.get("omitted_reason"))
    fmt = content.lstrip().startswith("<tool_use_error>")
    if tool == "Bash":
        cmd = (inp or {}).get("command")
        m = CC_EXIT_RE.match(content)
        rc = int(m.group(1)) if m else (1 if r.get("status") == "error" else 0)
        obs = content[m.end():] if m else content
        timeout = rc in (124, 137, 143) or bool(TIMEOUT_TXT_RE.search(obs[:300]))
        return cmd, None, ("" if omitted else obs), rc, fmt, timeout, bool(CC_TRUNC_RE.search(obs[-400:]))
    kind = "edit" if tool in CC_EDIT else "view" if tool in CC_VIEW else "search" if tool in CC_SEARCH else "other"
    rc = 1 if r.get("status") == "error" else 0
    obs = "" if omitted else (content if kind != "edit" else content[:200])
    return _tool_cmd(tool, inp), kind, obs, rc, fmt, False, bool(CC_TRUNC_RE.search(content[:400]))


def _cursor_grep_text(succ):
    lines = []
    trunc = bool(succ.get("clientTruncated") or succ.get("ripgrepTruncated"))
    for ws in (succ.get("workspaceResults") or {}).values():
        c = ws.get("content") or ws.get("files") or {}
        if isinstance(c, dict):
            trunc |= bool(c.get("clientTruncated") or c.get("ripgrepTruncated"))
            for fm in c.get("matches") or []:
                for m in fm.get("matches") or []:
                    lines.append(f"{fm.get('file')}:{m.get('lineNumber')}:{m.get('content')}")
            for f in c.get("files") or []:
                lines.append(str(f))
    for f in succ.get("files") or []:
        lines.append(str(f))
    return "\n".join(lines), trunc


def _cursor(tool, inp, r):
    c = r.get("content")
    omitted = bool(r.get("omitted_reason"))
    if isinstance(c, str) and not omitted:
        try:
            c = json.loads(c)
        except Exception:
            pass
    if isinstance(c, dict) and "error" in c and "success" not in c and "failure" not in c:
        return _tool_cmd(tool, inp), "none", _s(c["error"])[:2000], 1, True, TIMEOUT_TXT_RE.search(_s(c)) is not None, False
    if tool == "shell":
        cmd = (inp or {}).get("command")
        body = (c.get("success") or c.get("failure") or {}) if isinstance(c, dict) else {}
        obs = "" if omitted else (body.get("interleavedOutput") or (body.get("stdout") or "") + (body.get("stderr") or ""))
        rc = body.get("exitCode")
        rc = int(rc) if isinstance(rc, (int, float)) else (1 if r.get("status") == "error" else 0)
        timeout = bool(body.get("aborted"))
        return cmd, None, obs, rc, False, timeout, False
    kind = "edit" if tool in CUR_EDIT else "view" if tool in CUR_VIEW else "search" if tool in CUR_SEARCH else "other"
    succ = c.get("success") if isinstance(c, dict) else None
    rc = 0 if r.get("status") != "error" else 1
    trunc = False
    if omitted or not isinstance(succ, dict):
        obs = ""
    elif kind == "view":
        obs = _s(succ.get("content"))
    elif kind == "search":
        obs, trunc = _cursor_grep_text(succ)
    elif kind == "edit":
        obs = "edited"  # the result carries the whole file afterwards; the agent is shown a short diff
    else:
        obs = _s(succ)[:2000]
    return _tool_cmd(tool, inp), kind, obs, rc, False, False, trunc


def _codex(tool, inp, r):
    content = _s(r.get("content"))
    if tool != "shell":
        return _tool_cmd(tool, inp), "other", content[:2000], 0, False, False, False
    cmd = (inp or {}).get("command") or ""
    m = BASH_LC_RE.match(cmd)
    if m:
        cmd = m.group(2).replace("'\\''", "'") if m.group(1) == "'" else m.group(2).replace('\\"', '"')
    rc = r.get("exit_code")
    rc = int(rc) if isinstance(rc, (int, float)) else (1 if r.get("status") == "error" else 0)
    obs = "" if r.get("omitted_reason") else content
    return cmd, None, obs, rc, False, rc == 124, False


def _junie(e):
    """Junie agent_step -> (cmd, kind, obs, obs_chars, timeout)."""
    name = e.get("name") or ""
    content = e.get("content") or ""
    first = content.split("\n", 1)[0].strip()
    timeout = bool(TIMEOUT_TXT_RE.search(content))
    if name.startswith("Opened file"):
        m = JUNIE_RANGE_RE.match(first)
        if m:
            path, a, b = m.group(1), int(m.group(2)), int(m.group(3))
            synth = "\n".join(f"{path}:{i:06d}" for i in range(a, min(b, a + 2000) + 1))
            return f"@open {path} [{a}-{b}]", "view", synth, len(content), timeout
        path = first.split()[0] if first else ""
        synth = "\n".join(f"{path}:full:{i:03d}" for i in range(5))
        return f"@open {path}", "view", synth, len(content), timeout
    if name.startswith(("Found", "Searched")):
        return "@search " + name, "search", content, len(content), timeout
    if name.startswith("Edited"):
        return "@edit " + name + " " + first, "edit", content, len(content), timeout
    if name.startswith(("Web", "Fetch", "Discovering")):
        return "@other " + name, "other", content, len(content), timeout
    return name, None, content, len(content), timeout  # a shell command (first line)


def steps_from_cli(traj: dict, scaffold: str) -> list[dict]:
    events = traj["events"]
    results = {e["tool_call_id"]: e for e in events if e["type"] == "tool_result" and e.get("tool_call_id")}
    steps = []
    ctx = sum(len(_s(p.get("content"))) for p in traj.get("prompts") or [])
    thought = 0
    for e in events:
        t = e["type"]
        if t in ("assistant_message", "assistant_analysis"):
            thought += len(_s(e.get("content")))
            continue
        if scaffold == "junie" and t == "agent_step":
            cmd, kind, obs, oc, timeout = _junie(e)
            steps.append(_step(cmd, kind, obs, None, thought, ctx, timeout=timeout, obs_chars=oc))
            ctx += thought + oc
            thought = 0
            continue
        if scaffold == "codex" and t == "file_change":
            paths = sorted(c.get("path", "") for c in e.get("changes") or [])
            ok = e.get("status") in (None, "completed")
            steps.append(_step("@file_change " + " ".join(paths), "edit", "", 0 if ok else 1, thought, ctx))
            ctx += thought
            thought = 0
            continue
        if t != "tool_call":
            continue
        tool = e.get("tool") or e.get("name") or ""
        inp = e.get("input") if isinstance(e.get("input"), dict) else {"raw": _s(e.get("input"))}
        r = results.get(e.get("tool_call_id"), {})
        if scaffold == "claude-code":
            cmd, kind, obs, rc, fmt, to, tl = _cc(tool, inp, r)
        elif scaffold == "cursor":
            cmd, kind, obs, rc, fmt, to, tl = _cursor(tool, inp, r)
        elif scaffold == "codex":
            cmd, kind, obs, rc, fmt, to, tl = _codex(tool, inp, r)
        else:
            raise ValueError(scaffold)
        if fmt:
            cmd, kind = None, "none"
        elif kind is None:
            kind = None  # shell command: label_run classifies it with cmd_kind
        steps.append(_step(cmd, kind, obs, rc, thought, ctx, fmt=fmt, timeout=bool(to), too_long=bool(tl),
                           obs_chars=len(_s(r.get("content")))))
        ctx += thought + len(_s(r.get("content"))) + len(_s(e.get("input")))
        thought = 0
    if steps:
        steps[-1]["is_last"] = True
    return steps


__all__ = ["steps_from_cli", "cmd_kind"]
