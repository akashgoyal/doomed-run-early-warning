"""Convert SWE-rebench leaderboard trajectories (schema 1.1.0) into the step dicts that
drw.waste.label_run expects, so the same detectors run unchanged.

Common scaffold (`swelike-py`) only. Mapping:
- one step per tool_call; observation = its tool_result (content, or the error payload)
- format_error: the harness could not run the call (tool_call_not_invoked,
  multiple_tool_calls_extracted, cannot_extract_tool_call_arguments) or the tool name is
  not one of the scaffold's tools
- timeout: shell_command_timeout error, or exit code 124
- output overflow: result marked truncated, or a "too long" notice
- kind: from the tool for the scaffold's file tools (open/goto/scroll -> view, edit/replace/
  create/insert -> edit, search_* / find_file -> search, submit -> submit); bash commands
  are classified by drw.waste.cmd_kind
"""
from __future__ import annotations

import ast
import json
import re

VALID_TOOLS = {"bash_terminal", "open", "goto", "scroll_down", "scroll_up", "edit", "replace", "create", "insert",
               "search_file", "search_dir", "find_file", "submit"}
TOOL_KIND = {"open": "view", "goto": "view", "scroll_down": "view", "scroll_up": "view",
             "edit": "edit", "replace": "edit", "create": "edit", "insert": "edit",
             "search_file": "search", "search_dir": "search", "find_file": "search", "submit": "submit"}
FORMAT_ERR_TYPES = {"tool_call_not_invoked", "multiple_tool_calls_extracted", "cannot_extract_tool_call_arguments"}
TIMEOUT_RE = re.compile(r"(timed out|TimeoutExpired|shell_command_timeout)", re.I)
TOO_LONG_RE = re.compile(r"(output (was|is) too long|output truncated)", re.I)


def _parse_input(s):
    if isinstance(s, dict):
        return s
    for f in (json.loads, ast.literal_eval):
        try:
            v = f(s)
            if isinstance(v, dict):
                return v
        except Exception:
            pass
    return {"raw": s}


def _err(e):
    er = e.get("error")
    if isinstance(er, str):
        try:
            er = ast.literal_eval(er)
        except Exception:
            return {"type": er}
    return er if isinstance(er, dict) else {}


def steps_from_rebench(traj: dict) -> list[dict]:
    events = traj["events"]
    results = {}
    orphan_results = []  # results with no tool_call_id: harness-level failures
    for i, e in enumerate(events):
        if e["type"] == "tool_result":
            if e.get("tool_call_id"):
                results[e["tool_call_id"]] = e
            else:
                orphan_results.append((i, e))
    steps = []
    ctx = sum(len(str(p.get("content", ""))) for p in traj.get("prompts") or [])
    pending_thought = 0
    orphan_idx = {i for i, _ in orphan_results}
    for i, e in enumerate(events):
        t = e["type"]
        if t in ("assistant_message", "assistant_analysis"):
            n = len(str(e.get("content") or ""))
            pending_thought += n
            continue
        if t == "tool_result" and i in orphan_idx:
            er = _err(e)
            obs = json.dumps(er)[:2000]
            steps.append(dict(cmd=None, kind_hint="none", obs=obs, obs_chars=len(obs), thought_chars=pending_thought,
                              prompt_chars=ctx, returncode=None, format_error=True,
                              timeout=False, too_long=False, is_last=False))
            ctx += pending_thought + len(obs)
            pending_thought = 0
            continue
        if t != "tool_call":
            continue
        tool = e.get("tool") or ""
        args = _parse_input(e.get("input"))
        r = results.get(e.get("tool_call_id"), {})
        er = _err(r)
        etype = er.get("type") or ""
        if etype == "error_to_regenerate" and isinstance(er.get("context"), dict):
            etype = er["context"].get("type") or etype
        content = r.get("content")
        # no content and no error = the command printed nothing (e.g. `cat > file`, `mkdir`)
        obs = str(content) if content is not None else (json.dumps(er)[:4000] if er else "")
        fmt = tool not in VALID_TOOLS or etype in FORMAT_ERR_TYPES
        if fmt:
            cmd = None
            kind_hint = "none"
        elif tool == "bash_terminal":
            cmd = args.get("command") or args.get("raw")
            kind_hint = None
        else:
            target = args.get("path") or args.get("file") or args.get("filename") or args.get("line_number") or ""
            cmd = f"@{tool} {target} {json.dumps({k: v for k, v in args.items() if k not in ('path', 'file', 'filename')}, sort_keys=True)[:300]}"
            kind_hint = TOOL_KIND.get(tool)
        ec = r.get("exit_code", er.get("exit_code"))
        if ec is None:
            ec = 1 if r.get("status") == "error" else (0 if r else None)
        try:
            ec = int(ec) if ec is not None else None
        except Exception:
            ec = 1
        steps.append(dict(
            cmd=cmd, kind_hint=kind_hint, obs=obs, obs_chars=len(obs), thought_chars=pending_thought, prompt_chars=ctx,
            returncode=None if fmt else ec, format_error=fmt,
            timeout=(etype == "shell_command_timeout" or ec == 124 or bool(TIMEOUT_RE.search(obs[:1500]) and ec not in (0, None))),
            too_long=bool(r.get("truncated")) or bool(TOO_LONG_RE.search(obs[:500])), is_last=False))
        ctx += pending_thought + len(obs) + len(str(e.get("input") or ""))
        pending_thought = 0
    if steps:
        steps[-1]["is_last"] = True
    return steps
