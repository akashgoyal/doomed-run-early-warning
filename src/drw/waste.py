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


# ---------------------------------------------------------------------------------------------
# v2 rule set (2026-12-17). Designed on the 413 audited steps (results/labelling and
# results/labelling_cli, second pass in results/labelling_recheck) and evaluated on a fresh,
# separately drawn label sample (results/labelling_v2). v1 above stays the pre-specified
# definition; v2 is reported alongside it.
#   format_error       as v1
#   exact_repeat       as v1, but the workspace version only advances on edits that took effect
#   rerun_unchanged    a test/script run whose exact command already ran with no effective edit
#                      or environment change since (2609.30725's "test re-execution")
#   repeated_error     a failing command that (a) fails with the same error signature as an
#                      earlier failure and (b) is near-identical to that failing command (token
#                      Jaccard >= 0.6), with no effective edit or environment change in between
#   redundant_view     per-file reset (v1's w_redundant_view_pf), with failed edits not resetting;
#                      commands that run tests are not reads
# Near-identical means token Jaccard >= 0.6, except that commands carrying inline code (heredoc,
# python -c, cat >) or writing a file must be identical: a rewritten script is a change.
#   timeout            only a timeout of a command near-identical to an earlier timed-out command,
#                      with no effective edit or environment change in between (a first timeout
#                      tells the agent the command is slow)
# output_overflow is dropped: both label passes found 0/35 of its flags were waste.
WASTE_ORDER_V2 = ["format_error", "exact_repeat", "rerun_unchanged", "repeated_error", "redundant_view", "timeout"]

FAILED_EDIT_RE = re.compile(
    r"(no replacement was performed|did not appear verbatim|string to replace not found|old_str.{0,40}not found|"
    r"could not find (the )?(string|text|match)|no match(es)? found for|patch does not apply|hunk #\d+ failed|"
    r"can't find file to patch|patch failed|failed to apply|error applying|is not unique|multiple occurrences|"
    r"pattern not found|no such file or directory|permission denied|syntaxerror|edit (was )?rejected|"
    r"invalid (edit|patch)|unable to (apply|edit))", re.I)


def _toks(cmd: str) -> set[str]:
    return set(re.findall(r"[\w./-]+", cmd or ""))


def _similar(a: str, b: str, thr: float = 0.6) -> bool:
    A, B = _toks(a), _toks(b)
    return bool(A | B) and len(A & B) / len(A | B) >= thr


INLINE_CODE_RE = re.compile(r"(<<-?\s*['\"]?\w+|python3?\s+-c\s|node\s+-e\s|\bcat\s*>|\btee\s)")
TESTLIKE_RE = re.compile(r"(pytest|unittest|\btox\b|cargo\s+(test|check|build)|go\s+test|npm\s+(run\s+)?test|"
                         r"yarn\s+(run\s+)?test|pnpm\s+(run\s+)?test|\bjest\b|vitest|make\s+(test|check)|mvn\s|gradle)")


def _same_attempt(a: str, b: str) -> bool:
    """Near-identical retry. Commands that carry inline code or write a file count only if identical."""
    if INLINE_CODE_RE.search(a) or INLINE_CODE_RE.search(b) or EDIT_RE.search(a) or ENV_RE.search(a):
        return a == b
    return _similar(a, b)


def edit_took_effect(s: dict, cmd: str) -> bool:
    if s.get("returncode") not in (0, None):
        return False
    return not FAILED_EDIT_RE.search((s.get("obs") or "")[:3000])


def label_run_v2(steps: list[dict]) -> list[dict]:
    """Add v2 flags (w2_*, waste2_primary, wasted2) to steps already processed by label_run."""
    state = 0
    seen_cmd: dict[str, tuple[int, str]] = {}
    ran_at: dict[str, int] = {}
    failures: list[tuple[int, str, str]] = []   # (state, signature, cmd)
    timeouts: list[tuple[int, str]] = []        # (state, cmd)
    seen_pf: dict[str | None, set[str]] = {}
    for s in steps:
        cmd = norm_cmd(s["cmd"])
        kind = s["kind"]
        f = {k: False for k in WASTE_ORDER_V2}
        f["format_error"] = bool(s["format_error"])
        if cmd is not None and kind != "submit":
            nobs = norm_obs(s["obs"])
            if seen_cmd.get(cmd) == (state, nobs):
                f["exact_repeat"] = True
            testlike = kind == "run" or bool(TESTLIKE_RE.search(cmd))
            if testlike and ran_at.get(cmd) == state and not f["exact_repeat"]:
                f["rerun_unchanged"] = True
            if kind in ("view", "search") and not TESTLIKE_RE.search(cmd):
                L = _lines(s["obs"])
                if len(L) >= 5 and sum(any(l in b for b in seen_pf.values()) for l in L) / len(L) >= 0.8:
                    f["redundant_view"] = True
            rc = s.get("returncode")
            if rc not in (None, 0):
                sig = error_signature(s["obs"])
                if sig and any(st == state and sg == sig and _same_attempt(cmd, c) for st, sg, c in failures):
                    f["repeated_error"] = True
                failures.append((state, sig, cmd))
            if s["timeout"]:
                if any(st == state and _same_attempt(cmd, c) for st, c in timeouts):
                    f["timeout"] = True
                timeouts.append((state, cmd))
            seen_cmd[cmd] = (state, nobs)
            if testlike:
                ran_at[cmd] = state
            env = bool(ENV_RE.search(cmd))
            if (kind == "edit" or env) and edit_took_effect(s, cmd):
                state += 1
                tg = None if env else edit_targets(cmd)
                if tg is None:
                    seen_pf = {}
                else:
                    for k in list(seen_pf):
                        if k is None or k in tg:
                            del seen_pf[k]
        if s.get("obs"):
            src = read_source(cmd, kind) if cmd is not None else None
            seen_pf.setdefault(src, set()).update(_lines(s["obs"]))
        s.update({f"w2_{k}": v for k, v in f.items()})
        s["waste2_primary"] = next((k for k in WASTE_ORDER_V2 if f[k]), None)
        s["wasted2"] = s["waste2_primary"] is not None
    return steps
