"""Rule-based detectors for wasted agent steps.

Every detector looks only at the step and what came *before* it, so the same
labels can be used as early-warning features on a run prefix.

Step-level waste types (a step can match several; `waste_primary` picks one by
the order in WASTE_ORDER):
  format_error     reply had no single runnable command -> the call did nothing
  exact_repeat     same command already run with no file edit since, and it returned the
                   same output again (timings/addresses masked): no new information
  redundant_view   a read/search whose output (>=5 lines) was >=80% already shown since the
                   last edit: re-reading what the agent already saw
  repeated_error   failed with the same error as the previous failed step
  output_overflow  output too long and was cut by the scaffold
  timeout          command timed out

Variant (not in WASTE_ORDER, reported as a sensitivity check): `w_redundant_view_pf` is
redundant_view with a per-file reset. Lines shown by a read of a known file are kept per
file; an edit whose target files can be identified forgets only those files (plus output
not tied to a file, e.g. search and test output); an edit with unknown targets, or an
environment change, forgets everything, as the main rule does after every edit.
"""
from __future__ import annotations

import re
import shlex

WASTE_ORDER = ["format_error", "exact_repeat", "repeated_error", "redundant_view", "timeout", "output_overflow"]

EDIT_RE = re.compile(
    r"(sed\s+(-[a-zA-Z]*i|--in-place)|perl\s+-[a-zA-Z]*i|\btee\b|>>?\s*[\w./-]+|"
    r"\bpatch\b|git\s+(apply|checkout|restore|stash|reset)|\bmv\s|\bcp\s|\brm\s|"
    r"open\([^)]*['\"][wa]['\"]|write_text\(|\.write\()"
)
VIEW_CMDS = {"cat", "nl", "head", "tail", "less", "more", "sed", "awk"}
SEARCH_CMDS = {"grep", "rg", "find", "ls", "tree", "git"}
TEST_RE = re.compile(r"(pytest|python\s+-m\s+(pytest|unittest)|tox|runtests|\bpython3?\s+[\w./-]+\.py|python3?\s+-\s*<<|python3?\s+-c)")
SUBMIT_RE = re.compile(r"(MINI_SWE_AGENT_FINAL_OUTPUT|MICRO_SWE_AGENT_FINAL_OUTPUT|COMPLETE_TASK_AND_SUBMIT)")
SED_RANGE_RE = re.compile(r"sed\s+-n\s+['\"]?(\d+)\s*,\s*(\d+)\s*p")
HEAD_RE = re.compile(r"head\s+-(?:n\s*)?(\d+)")


ENV_RE = re.compile(r"(pip3?\s+install|python3?\s+-m\s+pip|conda\s+install|apt(-get)?\s+install|\bexport\s|setup\.py\s+(develop|install|build)|\bmake\b|git\s+commit)")
VOLATILE_RE = re.compile(r"\d+(\.\d+)?\s*(s|sec|seconds|ms)\b|0x[0-9a-fA-F]+|\d{4}-\d\d-\d\d[ T][\d:.]+|/tmp/[\w.-]+")


def norm_obs(obs: str) -> str:
    return VOLATILE_RE.sub("#", obs or "")


def norm_cmd(cmd: str | None) -> str | None:
    if cmd is None:
        return None
    return re.sub(r"\s+", " ", cmd.strip())


def cmd_kind(cmd: str | None) -> str:
    if cmd is None:
        return "none"
    if SUBMIT_RE.search(cmd):
        return "submit"
    if EDIT_RE.search(cmd) and not cmd.lstrip().startswith(("grep", "find", "ls")):
        return "edit"
    if TEST_RE.search(cmd):
        return "run"
    first = cmd.strip().split()[0] if cmd.strip() else ""
    first = first.split("/")[-1]
    if first in VIEW_CMDS:
        return "view"
    if first in SEARCH_CMDS or first == "cd":
        # `cd repo && nl -ba file` style
        rest = cmd.split("&&")[-1].strip().split()
        if rest and rest[0] in VIEW_CMDS:
            return "view"
        return "search"
    return "other"


def view_target(cmd: str) -> tuple[str, int, int] | None:
    """(file, start, end) for simple file reads; end=10**9 means to EOF."""
    seg = cmd.split("&&")[-1]
    seg = seg.split("|")[0] if "sed -n" not in seg else seg
    try:
        toks = shlex.split(seg)
    except ValueError:
        return None
    files = [t for t in toks[1:] if not t.startswith("-") and ("/" in t or "." in t) and not re.fullmatch(r"['\"]?\d+,\d+p['\"]?", t)]
    if not files:
        return None
    f = files[0]
    m = SED_RANGE_RE.search(cmd)
    if m:
        return f, int(m.group(1)), int(m.group(2))
    m = HEAD_RE.search(cmd)
    if m:
        return f, 1, int(m.group(1))
    return f, 1, 10**9


def error_signature(obs: str) -> str:
    """Last non-empty line of a failed command's output, digits/paths blurred."""
    body = re.sub(r"</?(output|returncode|output_head|output_tail|warning)[^>]*>", "\n", obs)
    lines = [l.strip() for l in body.splitlines() if l.strip() and not l.strip().isdigit()]
    if not lines:
        return ""
    sig = lines[-1][:200]
    sig = re.sub(r"0x[0-9a-f]+|\d+", "#", sig)
    return sig


TOOL_PATH_RE = re.compile(r'"(?:file_path|path|notebook_path|target_file)":\s*"([^"]+)"')
PATHLIKE_RE = re.compile(r"""(?<![\w])((?:[\w.-]+/)*[\w-]+\.[A-Za-z0-9]{1,6})(?![\w/])""")
REDIR_RE = re.compile(r"(?:>>?|\btee\s+(?:-a\s+)?)\s*['\"]?([\w./-]+)")
WHOLE_TREE_RE = re.compile(r"git\s+(checkout|restore|stash|reset|apply|am|merge|rebase|pull|clean)|\bpatch\b|\bfind\b.*-(delete|exec)|\bxargs\b")


def _base(path: str) -> str:
    return path.rstrip("/").split("/")[-1]


def edit_targets(cmd: str) -> set[str] | None:
    """Basenames of the files an edit-like step changes, or None if unknown/whole-tree."""
    if cmd.startswith("@"):
        if cmd.startswith("@file_change "):
            return {_base(p) for p in cmd.split()[1:]} or None
        m = TOOL_PATH_RE.findall(cmd)
        if m:
            return {_base(p) for p in m}
        toks = cmd.split(None, 2)  # SWE-rebench "@tool target {...}", Junie "@edit ... Updated a, b"
        if len(toks) >= 2 and "/" in toks[1] or (len(toks) >= 2 and "." in toks[1] and not toks[1].startswith("{")):
            return {_base(toks[1])}
        found = set(PATHLIKE_RE.findall(cmd))
        return {_base(p) for p in found} or None
    if WHOLE_TREE_RE.search(cmd):
        return None
    found = set(REDIR_RE.findall(cmd)) | set(PATHLIKE_RE.findall(cmd))
    found = {f for f in found if not f.startswith("&") and not f.isdigit() and f not in ("/dev/null",)}
    return {_base(p) for p in found} or None


def read_source(cmd: str, kind: str) -> str | None:
    """Basename of the single file a view step reads, else None."""
    if kind != "view":
        return None
    if cmd.startswith("@"):
        m = TOOL_PATH_RE.findall(cmd)
        if len(m) == 1:
            return _base(m[0])
        toks = cmd.split()
        return _base(toks[1]) if len(toks) > 1 and ("/" in toks[1] or "." in toks[1]) and not toks[1].startswith("{") else None
    vt = view_target(cmd)
    return _base(vt[0]) if vt else None


def _lines(obs: str) -> set[str]:
    return {l.strip() for l in (obs or "").splitlines() if len(l.strip()) > 8 and not l.lstrip().startswith("<")}


def label_run(steps: list[dict]) -> list[dict]:
    """Add kind + waste flags to each step dict (in place) and return it."""
    state = 0  # bumps after every edit-like step: crude "workspace version"
    seen_cmd: dict[str, tuple[int, str]] = {}
    seen_lines: set[str] = set()  # output lines shown since the last edit
    seen_pf: dict[str | None, set[str]] = {}  # per-file variant: source file (None = not a file read) -> lines
    last_err_sig = None
    for s in steps:
        cmd = norm_cmd(s["cmd"])
        kind = s.get("kind_hint") or cmd_kind(cmd)  # kind_hint: scaffold file tools (SWE-rebench)
        s["kind"] = kind
        flags = {k: False for k in WASTE_ORDER}
        flags["format_error"] = bool(s["format_error"])
        flags["timeout"] = bool(s["timeout"])
        flags["output_overflow"] = bool(s["too_long"])
        pf = False
        if cmd is not None and kind not in ("submit",):
            nobs = norm_obs(s["obs"])
            if seen_cmd.get(cmd) == (state, nobs):
                flags["exact_repeat"] = True
            if kind in ("view", "search"):
                L = _lines(s["obs"])
                if len(L) >= 5 and len(L & seen_lines) / len(L) >= 0.8:
                    flags["redundant_view"] = True
                if len(L) >= 5 and sum(any(l in b for b in seen_pf.values()) for l in L) / len(L) >= 0.8:
                    pf = True
            rc = s.get("returncode")
            if rc not in (None, 0):
                sig = error_signature(s["obs"])
                if sig and sig == last_err_sig:
                    flags["repeated_error"] = True
                last_err_sig = sig
            elif rc == 0:
                last_err_sig = None
            seen_cmd[cmd] = (state, nobs)
            if (kind == "edit" or ENV_RE.search(cmd)) and rc in (0, None):
                state += 1
                seen_lines = set()
                # a successful edit invalidates the read-cache
                tg = None if ENV_RE.search(cmd) else edit_targets(cmd)
                if tg is None:
                    seen_pf = {}
                else:
                    for k in list(seen_pf):
                        if k is None or k in tg:
                            del seen_pf[k]
        if s.get("obs"):
            seen_lines |= _lines(s["obs"])
            src = read_source(cmd, kind) if cmd is not None else None
            seen_pf.setdefault(src, set()).update(_lines(s["obs"]))
        s["w_redundant_view_pf"] = pf
        s.update({f"w_{k}": v for k, v in flags.items()})
        s["waste_primary"] = next((k for k in WASTE_ORDER if flags[k]), None)
        s["wasted"] = s["waste_primary"] is not None
        s["state"] = state
    return steps
