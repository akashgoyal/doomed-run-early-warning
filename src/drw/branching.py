"""E3 branching (docs/novelty_plan.md): continue a recorded run from its state after k model calls.

`call_units(messages)` splits a recorded mini-SWE-agent trajectory into model calls. A call is
either an assistant message with its observation messages, or a format-error feedback message
(model-format errors keep their usage on it; server-side parse errors have none).

`BranchAgent` is the control-arm `WasteAwareAgent` whose first k calls are not sent to the model:
- an assistant call is replayed: its recorded actions run in this (fresh) sandbox, so the sandbox
  reaches the run's state at k (mini-SWE-agent runs every command in a new subshell, so the state
  is the filesystem). The replayed output is compared with the recorded one (*fidelity*); the
  history the model later sees holds the recorded observation messages verbatim;
- a format-error call is re-raised as the same FormatError, so the consecutive-format-error
  counter and the waste tracker follow the original run.
From call k + 1 on, the agent queries the model as usual (new seed, same step limit counted from
the start, same exit rules).

A prefix is *faithful* if every replayed command gives the recorded return code and the recorded
output after masking digit runs, hex strings of 7+ characters and temporary paths.
"""
from __future__ import annotations

import copy
import re

from minisweagent.exceptions import FormatError

from drw.interventions import WasteAwareAgent, _flags

_MASKS = [(re.compile(r"/tmp/[^\s'\"/]+"), "/tmp/<tmp>"),
          (re.compile(r"\b[0-9a-fA-F]{7,}\b"), "<hex>"),
          (re.compile(r"\d+"), "<n>")]


def mask(text: str) -> str:
    text = text or ""
    for rx, rep in _MASKS:
        text = rx.sub(rep, text)
    return text


def _first_diff(recorded: str, new: str, width: int = 160) -> dict:
    """The first line that differs after masking (diagnostics only; not used by any analysis)."""
    r, n = mask(recorded).splitlines(), mask(new).splitlines()
    for i in range(max(len(r), len(n))):
        a, b = (r[i] if i < len(r) else "<end>"), (n[i] if i < len(n) else "<end>")
        if a != b:
            return dict(diff_line=i, lines_rec_new=[len(r), len(n)], rec=a[:width], new=b[:width])
    return dict(diff_line=None, lines_rec_new=[len(r), len(n)])


# Commands that only read the sandbox (post-hoc "state-faithful" sensitivity, docs/decisions.md 2026-12-24):
# a mismatch in their output (e.g. the order grep -R walks directories) cannot change the files later
# commands see. Anything else, any redirect to a file, tee, in-place edit or -exec counts as a write.
_READ_ONLY = {"grep", "egrep", "fgrep", "rg", "find", "ls", "cat", "head", "tail", "sed", "awk", "wc", "nl", "sort",
              "uniq", "cut", "tr", "pwd", "which", "echo", "printf", "true", "file", "stat", "tree", "less", "more",
              "diff", "realpath", "dirname", "basename", "cd", "xargs"}
_GIT_READ = {"log", "show", "diff", "status", "grep", "ls-files", "blame", "rev-parse", "branch"}
_SEG = re.compile(r"\|\||&&|[|;\n]")
_WRITE_REDIRECT = re.compile(r"(?<![0-9&])>{1,2}\s*(?!\s*/dev/null|&)")


def read_only(command: str) -> bool:
    c = re.sub(r"[0-9]?>\s*/dev/null|2>&1|>&2", " ", command or "")
    if _WRITE_REDIRECT.search(c) or "<<" in c or re.search(r"\btee\b|(?<!\S)(-exec|-execdir|-delete|-fprint)(?!\S)", c) \
            or re.search(r"\b(sed|perl)\b[^|;&]*(?<!\S)(-i\S*|--in-place\S*)(?!\S)", c):
        return False
    for seg in _SEG.split(c):
        w = seg.split()
        if not w:
            continue
        if w[0] == "xargs":
            w = w[1:] or ["true"]
            while w and w[0].startswith("-"):
                w = w[1:]
            w = w or ["true"]
        if w[0] == "git":
            if len(w) < 2 or w[1] not in _GIT_READ:
                return False
        elif w[0] not in _READ_ONLY:
            return False
    return True


def call_units(messages: list[dict]) -> list[dict]:
    """[{kind: 'assistant'|'format_error', message, observations}] in call order (after system and task)."""
    units = []
    for m in messages[2:]:
        ex = m.get("extra") or {}
        if m.get("role") == "assistant":
            units.append(dict(kind="assistant", message=m, observations=[]))
        elif ex.get("interrupt_type") == "FormatError":
            units.append(dict(kind="format_error", message=m, observations=[]))
        elif m.get("role") in ("tool", "user") and units and units[-1]["kind"] == "assistant":
            units[-1]["observations"].append(m)
        elif m.get("role") == "exit":
            break
    return units


def prefix_waste(messages: list[dict], k: int) -> dict:
    """Detector flags over the first k calls of a recorded run (the rule run_experiment.py uses for n_wasted)."""
    steps, wasted = 0, 0
    for u in call_units(messages)[:k]:
        drws = [o.get("extra", {}).get("drw") for o in u["observations"]] if u["kind"] == "assistant" \
            else [u["message"].get("extra", {}).get("drw")]
        for d in drws:
            if d is None:
                continue
            steps += 1
            wasted += bool(d["flags"]) and d["flags"] != ["redundant_view_pf"]
    return dict(prefix_steps=steps, prefix_wasted=wasted)


class BranchAgent(WasteAwareAgent):
    def __init__(self, model, env, *, recorded: list[dict], k: int, **kwargs):
        super().__init__(model, env, **kwargs)
        self.recorded = recorded
        self.units = call_units(recorded)[:k]
        self.k = k
        self.replayed = 0
        self.fidelity = dict(k=k, calls_replayed=0, commands=0, mismatches=0, first_mismatch=None,
                             header_matches=None, mismatch_list=[])

    def run(self, task: str = "", **kwargs) -> dict:
        if len(self.units) < self.k:
            raise ValueError(f"recorded run has {len(self.units)} calls, fewer than k={self.k}")
        return super().run(task, **kwargs)

    def step(self) -> list[dict]:
        if self.replayed >= self.k:
            return super().step()
        if self.replayed == 0:  # system and task prompt must be the recorded ones
            self.fidelity["header_matches"] = all(
                a.get("content") == b.get("content") for a, b in zip(self.messages[:2], self.recorded[:2]))
        u = self.units[self.replayed]
        self.replayed += 1
        self.fidelity["calls_replayed"] = self.replayed
        self.n_calls += 1
        if u["kind"] == "format_error":
            s = self.tracker.add_format_error()
            m = copy.deepcopy(u["message"])
            m.setdefault("extra", {})["drw"] = dict(flags=_flags(s), intervention=None, step=len(self.tracker.steps) - 1)
            m["extra"]["replayed"] = True
            raise FormatError(m)
        message = copy.deepcopy(u["message"])
        message.setdefault("extra", {})["replayed"] = True
        self.add_messages(message)
        new = self.execute_actions(message)  # runs the commands here; adds fresh observation messages
        rec = u["observations"]
        for j, (n, r) in enumerate(zip(new, rec)):
            self.fidelity["commands"] += 1
            ne, re_ = n.get("extra", {}), r.get("extra", {})
            same = ne.get("returncode") == re_.get("returncode") and mask(ne.get("raw_output")) == mask(re_.get("raw_output"))
            if not same:
                self.fidelity["mismatches"] += 1
                self.fidelity["mismatch_list"].append(dict(call=self.replayed, command=j))
                if self.fidelity["first_mismatch"] is None:
                    self.fidelity["first_mismatch"] = dict(call=self.replayed, command=j,
                                                           returncode=[re_.get("returncode"), ne.get("returncode")],
                                                           **_first_diff(re_.get("raw_output"), ne.get("raw_output")))
        if len(new) != len(rec):
            self.fidelity["mismatches"] += 1
            self.fidelity["mismatch_list"].append(dict(call=self.replayed, count=[len(rec), len(new)]))
            self.fidelity["first_mismatch"] = self.fidelity["first_mismatch"] or dict(call=self.replayed, count=[len(rec), len(new)])
        # the model sees the recorded observations verbatim (flags from the replay are kept for the tracker)
        if new:
            del self.messages[-len(new):]
        keep = []
        for n, r in zip(new, rec):
            r2 = copy.deepcopy(r)
            r2.setdefault("extra", {})["drw"] = n.get("extra", {}).get("drw", r2["extra"].get("drw"))
            r2["extra"]["replayed"] = True
            keep.append(r2)
        return self.add_messages(*keep)

    @property
    def faithful(self) -> bool:
        return self.fidelity["mismatches"] == 0 and self.fidelity["calls_replayed"] == self.k and self.fidelity["header_matches"] is not False


def mismatch_commands(recorded: list[dict], fidelity: dict) -> list[str | None] | None:
    """Recorded command text of every mismatch of one replay (None for an observation-count mismatch);
    None when unknown (rows written before mismatch_list existed, with more than one mismatch)."""
    lst = fidelity.get("mismatch_list")
    if lst is None:
        if fidelity.get("mismatches", 0) == 0:
            return []
        if fidelity.get("mismatches") != 1 or not fidelity.get("first_mismatch"):
            return None
        lst = [fidelity["first_mismatch"]]
    units, out = call_units(recorded), []
    for m in lst:
        if "count" in m or "command" not in m:
            out.append(None)
            continue
        acts = (units[m["call"] - 1]["message"].get("extra") or {}).get("actions") or []
        out.append(str(acts[m["command"]].get("command", "")) if m["command"] < len(acts) else None)
    return out


def state_faithful(recorded: list[dict], fidelity: dict) -> bool | None:
    """Post hoc: every mismatch is in a read-only command (True), some is not (False), unknown (None)."""
    if fidelity.get("header_matches") is False or fidelity.get("calls_replayed") != fidelity.get("k"):
        return False
    cmds = mismatch_commands(recorded, fidelity)
    if cmds is None:
        return None
    return all(c is not None and read_only(c) for c in cmds)
