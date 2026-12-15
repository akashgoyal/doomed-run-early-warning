"""Parse mini-SWE-agent trajectories into a common per-step table.

One row per agent step: the command it issued and what came back. Handles the
text format (one ```bash block per reply, observation in the next user message)
and a tool-call format (assistant.tool_calls + role=tool observation), in case
later scaffold versions use it.
"""
from __future__ import annotations

import glob
import json
import os
import re

BASH_RE = re.compile(r"```(?:bash|sh)?\s*\n(.*?)```", re.S)
RC_RE = re.compile(r"<returncode>\s*(-?\d+)\s*</returncode>")
FORMAT_ERR_RE = re.compile(r"(EXACTLY ONE (bash code block|action)|found \d+ actions|format error|Please always provide)", re.I)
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


def steps_from_messages(messages: list[dict]) -> list[dict]:
    """Pair each assistant turn with the observation that follows it."""
    steps = []
    ctx_chars = 0  # running size of the conversation the model sees (token proxy)
    i = 0
    n = len(messages)
    while i < n:
        m = messages[i]
        role = m.get("role")
        txt = _text(m.get("content"))
        if role != "assistant":
            ctx_chars += len(txt)
            i += 1
            continue
        prompt_chars = ctx_chars  # input size of this call
        cmd = None
        if m.get("tool_calls"):
            try:
                args = m["tool_calls"][0]["function"]["arguments"]
                args = json.loads(args) if isinstance(args, str) else args
                cmd = args.get("command") or args.get("cmd") or json.dumps(args)
            except Exception:
                cmd = None
        if cmd is None:
            blocks = BASH_RE.findall(txt)
            cmd = blocks[-1].strip() if len(blocks) == 1 else None
            n_blocks = len(blocks)
        else:
            n_blocks = 1
        ctx_chars += len(txt)
        # observation(s): following non-assistant messages
        obs_parts = []
        j = i + 1
        while j < n and messages[j].get("role") != "assistant":
            obs_parts.append(_text(messages[j].get("content")))
            j += 1
        obs = "\n".join(obs_parts)
        ctx_chars += len(obs)
        rc = RC_RE.search(obs)
        steps.append(
            dict(
                cmd=cmd,
                n_blocks=n_blocks,
                thought_chars=len(txt),
                obs=obs,
                obs_chars=len(obs),
                prompt_chars=prompt_chars,
                returncode=int(rc.group(1)) if rc else None,
                format_error=bool(cmd is None and FORMAT_ERR_RE.search(obs)) or (cmd is None and n_blocks != 1),
                timeout=bool(TIMEOUT_RE.search(obs[:2000])),
                too_long=bool(TOO_LONG_RE.search(obs[:600])),
                is_last=j >= n,
            )
        )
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
