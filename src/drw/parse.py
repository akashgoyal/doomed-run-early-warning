"""Parse mini-SWE-agent trajectories into a common per-step table.

One row per executed action: the command and what came back. Handles the v1 text
format (one bash block per reply, observation in the next user message) and the v2
tool-call formats (chat tool_calls, and the OpenAI Responses layout), preferring the
scaffold's own parsed `extra.actions` when recorded. Format errors are taken from the
scaffold's own rejection message, not re-derived.
"""
from __future__ import annotations

import glob
import json
import os
import re

BASH_RE = re.compile(r"```(?:bash|sh)?\s*\n(.*?)```", re.S)
RC_RE = re.compile(r"<returncode>\s*(-?\d+)\s*</returncode>")
BASH_CODE_RE = re.compile(r"<bash_code>(.*?)</bash_code>", re.S)
FORMAT_ERR_RE = re.compile(r"(EXACTLY ONE (bash code block|action)|found \d+ actions|format error|Please always provide|No tool calls found|Tool call error)", re.I)
TIMEOUT_RE = re.compile(r"(timed out|TimeoutExpired|has timed out)", re.I)
TOO_LONG_RE = re.compile(r"output of your last command was too long", re.I)


def _text(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):  # content blocks
        return "\n".join(c.get("text", "") if isinstance(c, dict) else str(c) for c in content)
    return str(content)


def load_traj(path: str) -> dict:
    with open(path) as f:
        return json.load(f)


def _is_call(m: dict) -> bool:
    return m.get("role") == "assistant" or m.get("object") == "response"


def _call_text(m: dict) -> str:
    if m.get("object") == "response":  # OpenAI Responses API layout
        parts = []
        for o in m.get("output") or []:
            if isinstance(o, dict) and o.get("type") == "message":
                parts.append(_text(o.get("content")))
        return "\n".join(parts)
    return _text(m.get("content"))


def _obs_text(m: dict) -> str:
    if m.get("type") == "function_call_output":
        return _text(m.get("output"))
    return _text(m.get("content"))


def _actions(m: dict, txt: str) -> list[str]:
    """Commands the scaffold executed for this call, best source first."""
    ex = m.get("extra")
    if isinstance(ex, dict) and isinstance(ex.get("actions"), list):
        return [a.get("command", "") if isinstance(a, dict) else str(a) for a in ex["actions"]]
    if m.get("tool_calls"):
        out = []
        for tc in m["tool_calls"]:
            try:
                args = tc["function"]["arguments"]
                args = json.loads(args) if isinstance(args, str) else args
                out.append(args.get("command") or args.get("cmd") or json.dumps(args))
            except Exception:
                pass
        return out
    blocks = BASH_RE.findall(txt) or BASH_CODE_RE.findall(txt)
    return [b.strip() for b in blocks]


def steps_from_messages(messages: list[dict]) -> list[dict]:
    """One step per executed action (a model call can issue several in v2 tool mode).

    A call that the scaffold rejected (format error) becomes one step with cmd=None.
    The call's prompt/thought size is charged to its first step.
    """
    steps = []
    ctx_chars = 0  # running size of the conversation the model sees (token proxy)
    i, n = 0, len(messages)
    while i < n:
        m = messages[i]
        if not _is_call(m):
            ctx_chars += len(_obs_text(m))
            i += 1
            continue
        prompt_chars = ctx_chars
        txt = _call_text(m)
        ctx_chars += len(txt)
        obs_list = []
        extra_rejects = []  # v2: a rejected reply is not stored, only the scaffold's error message
        j = i + 1
        while j < n and not _is_call(messages[j]):
            mj = messages[j]
            t = _obs_text(mj)
            exj = mj.get("extra") if isinstance(mj.get("extra"), dict) else {}
            if exj.get("interrupt_type") == "FormatError" or (
                    obs_list and FORMAT_ERR_RE.search(t[:800]) and not RC_RE.search(t[:200])):
                extra_rejects.append(t)
            else:
                obs_list.append(t)
            j += 1
        for t in extra_rejects:
            ctx_chars += len(t)
        for o in obs_list:
            ctx_chars += len(o)
        joined = "\n".join(obs_list)
        rejected = bool(FORMAT_ERR_RE.search(joined[:800])) and not RC_RE.search(joined[:200])
        acts = [] if rejected else _actions(m, txt)
        if not acts:
            # rejected call, or the final submission message without a command
            acts_obs = [(None, joined)]
        elif len(acts) == len(obs_list):
            acts_obs = list(zip(acts, obs_list))
        else:  # single text-mode action, observation possibly split across messages
            acts_obs = [(acts[0], joined)] + [(a, "") for a in acts[1:]]
        for k, (cmd, obs) in enumerate(acts_obs):
            rc = RC_RE.search(obs)
            steps.append(
                dict(
                    cmd=cmd,
                    call_index=i,
                    n_blocks=len(acts),
                    thought_chars=len(txt) if k == 0 else 0,
                    obs=obs,
                    obs_chars=len(obs),
                    prompt_chars=prompt_chars if k == 0 else 0,
                    returncode=int(rc.group(1)) if rc else None,
                    format_error=cmd is None and bool(FORMAT_ERR_RE.search(obs[:800])),
                    timeout=bool(TIMEOUT_RE.search(obs[:2000])),
                    too_long=bool(TOO_LONG_RE.search(obs[:600])),
                    is_last=j >= n,
                )
            )
        for t in extra_rejects:
            steps.append(dict(cmd=None, call_index=i, n_blocks=0, thought_chars=0, obs=t, obs_chars=len(t),
                              prompt_chars=0, returncode=None, format_error=True, timeout=False,
                              too_long=False, is_last=False))
        i = j
    return steps


def find_runs(raw_dir: str):
    """Yield (submission, instance_id, traj_path) for every trajectory on disk."""
    for sub in sorted(os.listdir(raw_dir)):
        for p in glob.glob(os.path.join(raw_dir, sub, "trajs", "*", "*.traj*")):
            if p.endswith(".part"):
                continue
            iid = os.path.basename(os.path.dirname(p))
            yield sub, iid, p


def labels_for_submission(sub_dir: str) -> dict[str, bool]:
    """instance_id -> resolved, from per-instance report.json, else sb-cli report."""
    lab: dict[str, bool] = {}
    for p in glob.glob(os.path.join(sub_dir, "logs", "*", "report.json")):
        try:
            d = json.load(open(p))
        except Exception:
            continue
        if "resolved" in d and not isinstance(d.get("resolved"), (dict, list)):
            # flat layout: {"resolved": bool, ...}; instance id is the folder name
            lab[os.path.basename(os.path.dirname(p))] = bool(d["resolved"])
            continue
        for iid, r in d.items():
            if isinstance(r, dict):
                lab[iid] = bool(r.get("resolved"))
    if lab:
        return lab
    reps = sorted(glob.glob(os.path.join(sub_dir, "trajs", "sb-cli-reports", "*.json")))
    # several partial reports may exist (re-runs); a later one overrides an earlier one
    for p in reps:
        try:
            d = json.load(open(p))
        except Exception:
            continue
        res = set(d.get("resolved_ids") or d.get("resolved") or [])
        for key in ("completed_ids", "submitted_ids", "unresolved_ids", "error_ids"):
            for iid in d.get(key) or []:
                lab.setdefault(iid, False)
        for iid in d.get("unresolved_ids") or []:
            lab[iid] = False
        for iid in res:
            lab[iid] = True
    return lab
