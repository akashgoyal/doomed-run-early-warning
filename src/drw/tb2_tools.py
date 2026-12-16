"""Convert Terminal-Bench 2.0 ATIF trajectories from tool-calling harnesses (Claude Code, Gemini CLI,
Codex-style exec, Judy, NexAU, Deep-Agents, vix, Wecode, ...) into the step dicts drw.waste.label_run
expects. Keystroke (tmux) harnesses such as Terminus-KIRA go through drw.tb2 instead.

One step per tool call, as for the SWE-rebench CLIs (src/drw/cli.py):

shell tools   cmd = the command text (a `bash -lc '...'` wrapper is removed). Exit code from the
              harness's own marker: "Exit code N" (Claude Code), "Exit Code: N" (Gemini CLI, NexAU),
              "Process exited with code N" (Codex exec), "<exit_code>N</exit_code>" (Judy),
              "[Command failed with exit code N]" (Deep-Agents), "[exit code: N]" (vix). No marker
              and no error -> 0. Harness wrapper lines (wall time, chunk id, PGID, policy notes)
              are stripped from the output.
file tools    read/view -> kind view, edits/writes/patches -> kind edit, ls/grep/glob -> search.
              Non-shell calls become `@tool {sorted JSON args}` so exact_repeat means same tool,
              same arguments.
other tools   planning, web search, sub-agents, waiting -> kind other (still actions).
format_error  the harness rejected the call: <tool_use_error>, InputValidationError, unknown tool,
              invalid arguments.
timeout       on a shell call: the harness's own timeout message or exit 124/137/143 (an expired
              wait/poll is not a timeout); plus a command reported still running that the agent later killed
              (kill_shell_command / TaskStop / KillShell / Ctrl-C via write_stdin).
too_long      the harness's own truncation notice ("Output too large", "truncated output",
              "[N characters truncated]", "content has been truncated", ...).
"""
from __future__ import annotations

import json
import re

SHELL = {"bash", "execute", "exec", "exec_command", "run_shell_command", "shell", "run_command", "terminal"}
VIEW = {"read", "read_file", "view", "view_file", "open_file", "cat"}
EDIT = {"edit", "write", "multiedit", "notebookedit", "write_file", "edit_file", "replace", "replace_file",
        "apply_patch", "str_replace", "create_file", "insert"}
SEARCH = {"ls", "list_directory", "grep", "glob", "glob_files", "search_file_content", "find", "list_files"}
POLL = {"wait_shell_command", "taskoutput", "bashoutput", "write_stdin"}
KILL = {"kill_shell_command", "taskstop", "killshell", "kill_shell", "kill"}
STILL_RUNNING_RE = re.compile(r"process has not exited yet|Process running with session ID|Command running in background", re.I)
EXIT_RES = [
    re.compile(r"^Exit code (-?\d+)", re.M),
    re.compile(r"^Exit Code: (-?\d+)", re.M),
    re.compile(r"Process exited with code (-?\d+)"),
    re.compile(r"<exit_code>(-?\d+)</exit_code>"),
    re.compile(r"\[Command (?:failed|succeeded) with exit code (-?\d+)\]"),
    re.compile(r"\[exit code: (-?\d+)\]"),
]
TIMEOUT_RE = re.compile(r"timed out after|exceeded the timeout|Command timed out|automatically cancelled because it exceeded|"
                        r"^Timeout:", re.I | re.M)
TRUNC_RE = re.compile(r"Output too large|truncated output|\[\d+ (characters|lines|tokens) truncated\]|tokens truncated|"
                      r"content has been truncated|exceeds maximum allowed tokens|output limited to \d+ bytes|"
                      r"Output truncated|\.\.\.\[truncated\]", re.I)
REJECT_RE = re.compile(r"<tool_use_error>|InputValidationError|^Error: (Unknown|Invalid|Missing) |Unknown tool|"
                       r"not a valid tool|Invalid (tool )?(arguments|parameters|input)|ToolRuntimeError|Tool .* not found", re.M)
WRAP_RE = re.compile(r"^(Chunk ID: \w+|Wall time: [\d.e-]+ seconds|Process exited with code -?\d+|Process running with session ID \d+|"
                     r"Original token count: \d+|Total output lines: \d+|Output:\s*(\(empty\))?|Process Group PGID: \d+|"
                     r"Exit Code: -?\d+|Exit code -?\d+|Background PIDs?:.*|Warning: truncated output.*|\[error\] tool reported failure)\s*$", re.M)
TAG_RE = re.compile(r"<(exit_code|command_id|pid)>-?\d*</\1>|</?(stdout|stderr)>")
POLICY_RE = re.compile(r"\[Execution policy note\].*", re.S)
BASH_LC_RE = re.compile(r"""^\s*(?:/bin/)?(?:ba)?sh\s+-l?c\s+(['"])(.*)\1\s*$""", re.S)
DROP_ARGS = {"description", "reason", "reason_to_increase_timeout", "timeout", "yield_time_ms", "max_output_tokens", "workdir",
             "is_background", "run_in_background", "justification"}


def _s(x):
    return x if isinstance(x, str) else ("" if x is None else json.dumps(x))


def _rc(content: str) -> int | None:
    for r in EXIT_RES:
        m = r.search(content)
        if m:
            return int(m.group(1))
    return None


def _dedupe(content: str) -> str:
    """Harbor's Claude Code export appends "[stdout]"/"[stderr]" copies and a "[metadata] {...}" blob."""
    c = content.split("\n[metadata]", 1)[0]
    if c.startswith("[metadata]"):
        c = ""
    m = re.search(r"\n\n\[(stdout|stderr)\]\n", c)
    if m:
        head = c[:m.start()]
        c = head if head.strip() else c[m.end():]
    return c


def _clean(content: str) -> str:
    c = POLICY_RE.sub("", content)
    c = re.sub(r"^Output: ", "", c, flags=re.M)
    c = re.sub(r"<command_execution_time>.*?</command_execution_time>", "", c)
    c = re.sub(r"\[Command (?:failed|succeeded) with exit code -?\d+\]|\[exit code: -?\d+\]", "", c)
    c = TAG_RE.sub("", c)
    c = WRAP_RE.sub("", c).rstrip()
    c = re.sub(r"\n*Error: Command failed with exit code -?\d+$", "", c)  # NexAU trailer on every failure
    return c.strip("\n")


def _kind(fn: str) -> str:
    f = fn.lower()
    if f in SHELL:
        return "shell"
    if f in VIEW:
        return "view"
    if f in EDIT:
        return "edit"
    if f in SEARCH:
        return "search"
    return "other"


def _shell_cmd(args: dict) -> str:
    c = args.get("command") or args.get("cmd") or args.get("keystrokes") or ""
    if isinstance(c, list):
        c = " ".join(map(str, c))
    m = BASH_LC_RE.match(c)
    return m.group(2) if m else c


def _tool_cmd(fn, args):
    a = {k: v for k, v in (args or {}).items() if k not in DROP_ARGS}
    return f"@{fn} " + json.dumps(a, sort_keys=True, default=str)[:400]


def steps_from_tools(traj: dict) -> list[dict]:
    steps: list[dict] = []
    ctx = 0
    pending: list[int] = []  # shell steps reported still running
    for e in traj.get("steps") or []:
        if not isinstance(e, dict):
            continue
        msg = _s(e.get("message"))
        if e.get("source") != "agent":
            ctx = len(msg) if e.get("step_id", 1) == 1 or "summar" in msg[:200].lower() else ctx + len(msg)
            continue
        tcs = e.get("tool_calls") or []
        res = [r for r in ((e.get("observation") or {}).get("results") or []) if isinstance(r, dict)]
        by_id = {r.get("source_call_id"): _s(r.get("content")) for r in res}
        thought = len(msg) + len(_s(e.get("reasoning_content")))
        for i, tc in enumerate(tcs):
            fn = tc.get("function_name") or "?"
            args = tc.get("arguments") if isinstance(tc.get("arguments"), dict) else {"raw": _s(tc.get("arguments"))}
            content = by_id.get(tc.get("tool_call_id"))
            if content is None:
                content = _s(res[i].get("content")) if len(res) == len(tcs) else ""
            content = _dedupe(content)
            k = _kind(fn)
            fmt = bool(REJECT_RE.search(content[:400]))
            rc = _rc(content)
            # only executed commands can time out; an expired wait/poll on a running process is not a timeout
            timeout = k == "shell" and (bool(TIMEOUT_RE.search(content[:600])) or rc in (124, 137, 143))
            obs = _clean(content)
            fl = fn.lower()
            if k == "shell":
                cmd, kind_hint = _shell_cmd(args), None
                if rc is None:
                    rc = 1 if (fmt or timeout) else 0
            elif not {k2: v for k2, v in args.items() if k2 not in DROP_ARGS} and not content.strip():
                cmd, kind_hint = None, "other"  # call logged without arguments or result (e.g. Wecode web_search): not comparable
            else:
                cmd = _tool_cmd(fn, args)
                kind_hint = {"view": "view", "edit": "edit", "search": "search"}.get(k, "other")
                rc = 1 if (fmt or (rc not in (None, 0))) else 0
                if kind_hint == "edit":
                    obs = obs[:200]
            if fl == "write_stdin" and "\u0003" in _s(args.get("chars")):
                fl = "kill"
            if fl in KILL or (k == "shell" and re.match(r"\s*(pkill|kill|killall)\b", cmd or "")):
                for j in pending:
                    steps[j]["timeout"] = True
                pending = []
            steps.append(dict(cmd=cmd, kind_hint=kind_hint, obs=obs if not fmt else content[:300], obs_chars=len(content),
                              thought_chars=thought if i == 0 else len(json.dumps(args, default=str)),
                              prompt_chars=ctx, returncode=None if fmt else rc, format_error=fmt, timeout=timeout,
                              too_long=bool(TRUNC_RE.search(content)), is_last=False))
            running = bool(STILL_RUNNING_RE.search(content[:300]))
            if k == "shell" and running:
                pending.append(len(steps) - 1)
            elif fl in POLL and not running and _rc(content) is not None:
                pending = []  # the background command finished on its own
            ctx += (thought if i == 0 else 0) + len(content) + len(json.dumps(args, default=str))
        if not tcs:
            ctx += thought
    if steps:
        steps[-1]["is_last"] = True
    return steps
