"""Rule-based detectors for wasted agent steps.

Every detector looks only at the step and what came *before* it, so the same
labels can be used as early-warning features on a run prefix.

Step-level waste types (a step can match several; `waste_primary` picks one by
the order in WASTE_ORDER):
  format_error     reply had no single runnable command -> the call did nothing
  exact_repeat     same command already run with no file edit since
  redundant_view   re-reading a file region already read with no edit since
  repeated_error   failed with the same error as the previous failed step
  output_overflow  output too long and was cut by the scaffold
  timeout          command timed out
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


def label_run(steps: list[dict]) -> list[dict]:
    """Add kind + waste flags to each step dict (in place) and return it."""
    state = 0  # bumps after every edit-like step: crude "workspace version"
    seen_cmd: dict[str, int] = {}
    views: list[tuple[str, int, int, int]] = []  # (file, a, b, state)
    last_err_sig = None
    for s in steps:
        cmd = norm_cmd(s["cmd"])
        kind = cmd_kind(cmd)
        s["kind"] = kind
        flags = {k: False for k in WASTE_ORDER}
        flags["format_error"] = bool(s["format_error"])
        flags["timeout"] = bool(s["timeout"])
        flags["output_overflow"] = bool(s["too_long"])
        if cmd is not None and kind not in ("submit",):
            if seen_cmd.get(cmd) == state:
                flags["exact_repeat"] = True
            if kind == "view":
                t = view_target(cmd)
                if t:
                    f, a, b = t
                    for (f2, a2, b2, st2) in views:
                        if f2 == f and st2 == state:
                            ov = max(0, min(b, b2) - max(a, a2) + 1)
                            span = (min(b, 10**6) - a + 1)
                            if span > 0 and ov / span >= 0.5:
                                flags["redundant_view"] = True
                                break
                    views.append((f, a, b, state))
            rc = s.get("returncode")
            if rc not in (None, 0):
                sig = error_signature(s["obs"])
                if sig and sig == last_err_sig:
                    flags["repeated_error"] = True
                last_err_sig = sig
            elif rc == 0:
                last_err_sig = None
            seen_cmd[cmd] = state
            if kind == "edit" and rc in (0, None):
                state += 1
                # a successful edit invalidates the read-cache
        s.update({f"w_{k}": v for k, v in flags.items()})
        s["waste_primary"] = next((k for k in WASTE_ORDER if flags[k]), None)
        s["wasted"] = s["waste_primary"] is not None
        s["state"] = state
    return steps
