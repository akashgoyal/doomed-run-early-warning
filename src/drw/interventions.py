"""Waste-aware agent for mini-SWE-agent v2: detector-triggered, inference-time interventions.

`WasteTracker` labels each executed action online with exactly the offline detectors
(`drw.waste.label_run` on the history so far; runs have at most a few hundred actions).

`WasteAwareAgent` subclasses mini-SWE-agent's `DefaultAgent`. With `arm="control"` it only logs
the tracker's flags; the model sees the normal observation. With `arm="intervene"` it changes
what the model *sees* (never what is executed):

- exact_repeat: the same command with the same output and no successful edit since. The output
  is replaced by a one-line pointer to the earlier step.
- redundant_view (per-file rule): a read whose lines were nearly all shown already, with no edit
  to that file since. Only the unseen lines are shown, after a one-line notice.
- repeated_error: the same error signature as the previous failed command. The output is kept
  and a one-line nudge is appended.

Every observation message carries `extra.drw` = {flags, intervention, true_chars, shown_chars}
so cost and behaviour can be analysed per step. Arms are otherwise identical (same prompts,
limits and environment).
"""
from __future__ import annotations

from minisweagent.agents.default import AgentConfig, DefaultAgent
from minisweagent.exceptions import FormatError

from drw.waste import ENV_RE, _base, _lines, edit_targets, label_run, norm_cmd, read_source

TOO_LONG = 10_000  # mini-SWE-agent swebench.yaml truncates outputs at this length

NOTICE_REPEAT = ("[Not shown again: this exact command already ran at step {k} and produced identical output, "
                 "and no file has been changed since. Re-running it gives no new information.]")
NOTICE_VIEW = ("[{pct}% of these lines were already shown to you (last at step {k}) and {file} has not been changed "
               "since. Showing only the {n} new line(s) below.]")
NOTICE_ERROR = ("\n[Note: this is the same error as your previous failed command (step {k}). Retrying without a "
                "change will fail again; change the code or the approach first.]")


class WasteTracker:
    def __init__(self):
        self.steps: list[dict] = []
        self.shown: list[set[str]] = []  # lines actually shown to the model per step

    def add(self, cmd: str, output: dict) -> dict:
        obs = output.get("output", "") or ""
        rc = output.get("returncode")
        timeout = rc == -1 and "Timeout" in str(output.get("extra", {}).get("exception_type", ""))
        self.steps.append(dict(cmd=cmd, obs=obs, returncode=rc, format_error=False,
                               timeout=timeout, too_long=len(obs) >= TOO_LONG))
        label_run(self.steps)
        return self.steps[-1]

    def add_format_error(self):
        self.steps.append(dict(cmd=None, obs="", returncode=None, format_error=True, timeout=False, too_long=False))
        label_run(self.steps)
        return self.steps[-1]

    def earlier_same(self, i: int) -> int | None:
        """Step index of the last earlier run of the same normalised command."""
        c = norm_cmd(self.steps[i]["cmd"])
        for j in range(i - 1, -1, -1):
            if norm_cmd(self.steps[j]["cmd"]) == c:
                return j
        return None

    def last_failed(self, i: int) -> int | None:
        for j in range(i - 1, -1, -1):
            if self.steps[j].get("returncode") not in (None, 0):
                return j
        return None

    def last_overlap(self, i: int, lines: set[str]) -> int | None:
        best, k = 0, None
        for j in range(i - 1, -1, -1):
            n = len(lines & _lines(self.steps[j]["obs"]))
            if n > best:
                best, k = n, j
        return k

    def seen_since_edit(self, i: int, src: str | None) -> set[str]:
        """Lines shown since the last successful edit that could have changed `src` (per-file rule)."""
        seen: set[str] = set()
        for j in range(i - 1, -1, -1):
            t = self.steps[j]
            cmd = norm_cmd(t["cmd"])
            if cmd and (t.get("kind") == "edit" or ENV_RE.search(cmd)) and t.get("returncode") in (0, None):
                tg = None if ENV_RE.search(cmd) else edit_targets(cmd)
                if tg is None or (src is not None and src in tg) or src is None:
                    break
            seen |= _lines(t["obs"])
        return seen


class WasteAwareConfig(AgentConfig):
    arm: str = "control"  # "control" | "intervene"
    interventions: list[str] = ["exact_repeat", "redundant_view", "repeated_error"]


class WasteAwareAgent(DefaultAgent):
    def __init__(self, model, env, **kwargs):
        super().__init__(model, env, config_class=WasteAwareConfig, **kwargs)
        self.tracker = WasteTracker()

    def step(self) -> list[dict]:
        try:
            message = self.query()
        except FormatError as e:
            s = self.tracker.add_format_error()
            for m in e.messages:
                m.setdefault("extra", {})["drw"] = dict(flags=_flags(s), intervention=None, step=len(self.tracker.steps) - 1)
            raise
        return self.execute_actions(message)

    def execute_actions(self, message: dict) -> list[dict]:
        actions = message.get("extra", {}).get("actions", [])
        outputs, logs = [], []
        for action in actions:
            out = self.env.execute(action)
            s = self.tracker.add(action.get("command", ""), out)
            i = len(self.tracker.steps) - 1
            shown, kind = self._maybe_intervene(i, s, out)
            logs.append(dict(step=i, flags=_flags(s), intervention=kind,
                             true_chars=len(out.get("output", "") or ""), shown_chars=len(shown.get("output", "") or "")))
            outputs.append(shown)
        msgs = self.model.format_observation_messages(message, outputs, self.get_template_vars())
        for m, lg in zip(msgs, logs):
            m.setdefault("extra", {})["drw"] = lg
        return self.add_messages(*msgs)

    def _maybe_intervene(self, i: int, s: dict, out: dict) -> tuple[dict, str | None]:
        if self.config.arm != "intervene" or not out.get("output"):
            return out, None
        text, kind = decide(self.tracker, i, out["output"], set(self.config.interventions))
        return ({**out, "output": text} if kind else out), kind


def decide(tracker: WasteTracker, i: int, text: str, on: set[str]) -> tuple[str, str | None]:
    """What the model is shown for step i (labelled in tracker.steps) under the interventions in `on`."""
    s = tracker.steps[i]
    if s["w_exact_repeat"] and "exact_repeat" in on:
        return NOTICE_REPEAT.format(k=tracker.earlier_same(i)), "exact_repeat"
    if s["w_redundant_view_pf"] and "redundant_view" in on and s["kind"] in ("view", "search"):
        src = read_source(norm_cmd(s["cmd"]), s["kind"])
        seen = tracker.seen_since_edit(i, src)
        L = _lines(text)
        if L and len(L & seen) / len(L) >= 0.8:
            new = [l for l in text.splitlines() if len(l.strip()) > 8 and l.strip() not in seen]  # as in _lines
            pct = round(100 * len(L & seen) / len(L))
            body = NOTICE_VIEW.format(pct=pct, k=tracker.last_overlap(i, L), file=src or "that output", n=len(new))
            return body + ("\n" + "\n".join(new) if new else ""), "redundant_view"
    if s["w_repeated_error"] and "repeated_error" in on:
        return text + NOTICE_ERROR.format(k=tracker.last_failed(i)), "repeated_error"
    return text, None


def _flags(s: dict) -> list[str]:
    keys = ["format_error", "exact_repeat", "repeated_error", "redundant_view", "timeout", "output_overflow"]
    f = [k for k in keys if s.get(f"w_{k}")]
    if s.get("w_redundant_view_pf"):
        f.append("redundant_view_pf")
    return f
