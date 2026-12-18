"""Waste analysis for agent runs: how many steps, and how much output, went to wasted effort.

Command line:
    python -m drw.analyze PATH [PATH ...] [--out DIR] [--format auto|generic|mini|atif|openhands]
    drw-waste PATH ...                    (same, once the package is installed)

PATH can be a file or a directory (searched recursively for *.json / *.jsonl). Accepted inputs:
  generic    one run per JSON object, or one per line in a .jsonl file:
             {"run_id": "...", "resolved": true|false (optional),
              "steps": [{"cmd": "...", "output": "...", "exit_code": 0,
                         "timeout": false, "format_error": false, "kind": "view|edit|run|..."}]}
             Only "cmd" and "output" are needed; a step the agent could not issue (malformed tool
             call) is {"cmd": null, "format_error": true}.
  mini       a mini-SWE-agent / SWE-agent trajectory (*.traj.json with "messages")
  atif       a Harbor / Terminal-Bench ATIF trajectory.json (Terminus keystrokes or tool calls)
  openhands  a list of OpenAI-style chat messages with tool calls (OpenHands)

Outputs in --out (default ./waste_report): runs.csv (one row per run), steps.csv (every wasted
step, with its rule and command), summary.json. A short report is printed.

Python:
    from drw.analyze import analyze_steps, analyze_file
    report = analyze_steps([{"cmd": "ls", "output": "a b"}, {"cmd": "ls", "output": "a b"}])
    report["summary"]["waste_rate"]       # 0.5: the second ls repeated the first with nothing changed

The labels are the v2 rules (see src/drw/waste.py and docs/BRIEF.md): format_error, exact_repeat,
repeated_error, redundant_view and timeout, with precision 0.91 on a held-out audited sample.
rerun_unchanged is reported separately (precision too low to count as waste). The rules miss much
waste (recall about 0.3), so the rates are lower bounds. Waste rate measures cost; it does not tell
whether a run will fail (docs/BRIEF.md, section 4).
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from collections import Counter

from drw.waste import WASTE_ORDER_V2, label_run, label_run_v2

COUNTED = [k for k in WASTE_ORDER_V2 if k != "rerun_unchanged"]  # the "v2_final" rule set
CHARS_PER_TOKEN = 4.0  # rough conversion for the token estimates in the report


# ----------------------------------------------------------------------------- input formats
def steps_from_generic(run: dict) -> list[dict]:
    out = []
    for st in run.get("steps") or []:
        cmd = st.get("cmd", st.get("command"))
        obs = st.get("output", st.get("obs", st.get("observation"))) or ""
        obs = obs if isinstance(obs, str) else json.dumps(obs)
        s = dict(cmd=cmd if cmd is None or isinstance(cmd, str) else json.dumps(cmd), obs=obs,
                 returncode=st.get("exit_code", st.get("returncode")),
                 format_error=bool(st.get("format_error", cmd is None)), timeout=bool(st.get("timeout", False)),
                 too_long=bool(st.get("truncated", False)), obs_chars=len(obs),
                 prompt_chars=st.get("prompt_chars", 0), thought_chars=st.get("thought_chars", 0))
        if st.get("kind"):
            s["kind_hint"] = st["kind"]
        out.append(s)
    return out


def _messages_of(d: dict) -> list[dict]:
    if "messages" in d:
        return d["messages"]
    if "history" in d:
        return d["history"]
    out = []
    for t in d["trajectory"]:
        out.append({"role": "assistant", "content": t.get("response") or t.get("thought", "")})
        out.append({"role": "user", "content": t.get("observation", "")})
    return out


def detect_format(obj) -> str:
    if isinstance(obj, list):
        return "openhands" if any(isinstance(m, dict) and m.get("tool_calls") for m in obj) else "mini"
    if not isinstance(obj, dict):
        raise NotARun("unrecognised run: expected a JSON object or a list of messages")
    st = obj.get("steps")
    if isinstance(st, list) and st and isinstance(st[0], dict):
        if "source" in st[0] or "step_id" in st[0]:
            return "atif"
        return "generic"
    if isinstance(st, list):
        return "generic"
    if any(k in obj for k in ("messages", "history", "trajectory")):
        msgs = obj.get("messages")
        if isinstance(msgs, list) and any(isinstance(m, dict) and m.get("tool_calls") for m in msgs) \
                and not obj.get("info", {}).get("mini_version"):
            return "openhands"
        return "mini"
    raise NotARun("unrecognised run format; pass --format")


def to_steps(obj, fmt: str = "auto") -> list[dict]:
    fmt = detect_format(obj) if fmt == "auto" else fmt
    if fmt == "generic":
        return steps_from_generic(obj)
    if fmt == "mini":
        from drw.parse import steps_from_messages
        return steps_from_messages(obj if isinstance(obj, list) else _messages_of(obj))
    if fmt == "atif":
        from drw.tb2 import steps_from_tb2
        from drw.tb2_tools import steps_from_tools
        keys = any(tc.get("function_name") == "bash_command" for e in obj.get("steps") or [] if isinstance(e, dict)
                   for tc in (e.get("tool_calls") or []))
        return steps_from_tb2(obj) if keys else steps_from_tools(obj)
    if fmt == "openhands":
        from drw.openhands import steps_from_openhands
        return steps_from_openhands(obj if isinstance(obj, list) else obj["messages"])
    raise ValueError(f"unknown format {fmt}")


# ----------------------------------------------------------------------------- analysis
def analyze_steps(steps: list[dict], run_id: str = "run", resolved: bool | None = None) -> dict:
    """Label steps (dicts with cmd/obs/returncode/format_error/timeout/too_long, or generic
    cmd/output/exit_code) and return {"summary": {...}, "steps": [...]}."""
    if steps and "obs" not in steps[0] and "output" in steps[0]:
        steps = steps_from_generic({"steps": steps})
    for s in steps:
        s.setdefault("obs", "")
        s.setdefault("returncode", None)
        s.setdefault("format_error", s.get("cmd") is None)
        s.setdefault("timeout", False)
        s.setdefault("too_long", False)
    label_run(steps)
    label_run_v2(steps)
    per_step, counts = [], Counter()
    n_wasted = wasted_obs = total_obs = wasted_ctx = total_ctx = rerun = 0
    for i, s in enumerate(steps):
        rule = next((k for k in COUNTED if s[f"w2_{k}"]), None)
        oc = s.get("obs_chars") or len(s.get("obs") or "")
        ctx = (s.get("prompt_chars") or 0) + 4 * (s.get("thought_chars") or 0)
        total_obs += oc
        total_ctx += ctx
        rerun += bool(s["w2_rerun_unchanged"])
        if rule:
            n_wasted += 1
            counts[rule] += 1
            wasted_obs += oc
            wasted_ctx += ctx
        per_step.append(dict(run_id=run_id, step=i, kind=s["kind"], wasted=bool(rule), rule=rule,
                             rerun_unchanged=bool(s["w2_rerun_unchanged"]), returncode=s.get("returncode"),
                             output_chars=oc, cmd=(s.get("cmd") or "")[:300]))
    n = len(steps)
    summary = dict(run_id=run_id, resolved=resolved, n_steps=n, n_wasted=n_wasted,
                   waste_rate=round(n_wasted / n, 4) if n else 0.0,
                   wasted_output_share=round(wasted_obs / total_obs, 4) if total_obs else 0.0,
                   wasted_cost_share=round(wasted_ctx / total_ctx, 4) if total_ctx else None,
                   n_rerun_unchanged=rerun, **{f"n_{k}": counts[k] for k in COUNTED})
    return dict(summary=summary, steps=per_step)


class NotARun(ValueError):
    pass


def _run_name(path: str) -> str:
    parts = os.path.normpath(path).split(os.sep)
    name = parts[-1]
    if name == "trajectory.json":  # Harbor layout: <trial>/agent/trajectory.json
        return parts[-3] if len(parts) >= 3 and parts[-2] == "agent" else parts[-2] if len(parts) >= 2 else name
    for ext in (".traj.json", ".jsonl", ".json"):
        if name.endswith(ext):
            return name[: -len(ext)]
    return name


def _iter_runs(path: str, fmt: str):
    """Yield (run_id, run object, resolved) for every run in a file."""
    base = _run_name(path)
    if path.endswith(".jsonl"):
        with open(path) as f:
            for i, line in enumerate(f):
                if line.strip():
                    obj = json.loads(line)
                    rid = obj.get("run_id", f"{base}:{i}") if isinstance(obj, dict) else f"{base}:{i}"
                    yield rid, obj, obj.get("resolved") if isinstance(obj, dict) else None
        return
    with open(path) as f:
        obj = json.load(f)
    if isinstance(obj, dict) and isinstance(obj.get("runs"), list):
        for i, r in enumerate(obj["runs"]):
            yield r.get("run_id", f"{base}:{i}"), r, r.get("resolved")
        return
    rid = obj.get("run_id", base) if isinstance(obj, dict) else base
    res = obj.get("resolved") if isinstance(obj, dict) else None
    if res is None:
        res = _harbor_outcome(path)
    yield rid, obj, res


def _harbor_outcome(path: str) -> bool | None:
    """Harbor keeps the verifier result next to the trajectory: <trial>/result.json."""
    d = os.path.dirname(os.path.abspath(path))
    p = os.path.join(os.path.dirname(d), "result.json") if os.path.basename(d) == "agent" else None
    if not p or not os.path.exists(p):
        return None
    try:
        with open(p) as f:
            rew = ((json.load(f).get("verifier_result") or {}).get("rewards") or {}).get("reward")
        return None if rew is None else float(rew) >= 1.0
    except (ValueError, OSError, AttributeError):
        return None


def analyze_file(path: str, fmt: str = "auto") -> list[dict]:
    """Analyse every run in one file; returns a list of analyze_steps results."""
    return [analyze_steps(to_steps(obj, fmt), rid, res) for rid, obj, res in _iter_runs(path, fmt)]


def _files(paths):
    for p in paths:
        if os.path.isdir(p):
            for root, _, names in os.walk(p):
                for n in sorted(names):
                    if n.endswith((".json", ".jsonl")) and n not in ("config.json", "result.json", "results.json"):
                        yield os.path.join(root, n)
        else:
            yield p


def _report(runs: list[dict]) -> dict:
    n_steps = sum(r["n_steps"] for r in runs)
    n_w = sum(r["n_wasted"] for r in runs)
    rates = sorted(r["waste_rate"] for r in runs)
    out = dict(n_runs=len(runs), n_steps=n_steps, n_wasted=n_w,
               waste_rate_pooled=round(n_w / n_steps, 4) if n_steps else 0.0,
               waste_rate_median_run=rates[len(rates) // 2] if rates else 0.0,
               runs_with_any_waste=sum(r["n_wasted"] > 0 for r in runs),
               by_rule={k: sum(r[f"n_{k}"] for r in runs) for k in COUNTED},
               n_rerun_unchanged=sum(r["n_rerun_unchanged"] for r in runs))
    wo = [r for r in runs if r["n_steps"]]
    if wo:
        out["wasted_output_share_mean"] = round(sum(r["wasted_output_share"] for r in wo) / len(wo), 4)
    cs = [r["wasted_cost_share"] for r in runs if r["wasted_cost_share"] is not None]
    if cs:
        out["wasted_cost_share_mean"] = round(sum(cs) / len(cs), 4)
    for flag in (True, False):
        g = [r for r in runs if r["resolved"] is flag]
        if g:
            s = sum(r["n_steps"] for r in g)
            out[f"waste_rate_{'resolved' if flag else 'unresolved'}"] = round(sum(r["n_wasted"] for r in g) / s, 4) if s else 0.0
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="Report wasted effort in agent runs.")
    ap.add_argument("paths", nargs="+", help="trajectory files or directories")
    ap.add_argument("--format", default="auto", choices=["auto", "generic", "mini", "atif", "openhands"])
    ap.add_argument("--out", default="waste_report", help="output directory")
    ap.add_argument("--all-steps", action="store_true", help="write every step to steps.csv, not only wasted ones")
    ap.add_argument("--top", type=int, default=5, help="runs to list in the printed report")
    a = ap.parse_args(argv)

    runs, steps, errors, skipped = [], [], [], []
    explicit = {os.path.normpath(p) for p in a.paths if not os.path.isdir(p)}
    for p in _files(a.paths):
        try:
            for r in analyze_file(p, a.format):
                runs.append(r["summary"])
                steps.extend(s for s in r["steps"] if a.all_steps or s["wasted"])
        except NotARun as e:  # e.g. evaluation reports or configs found while walking a directory
            (errors if os.path.normpath(p) in explicit else skipped).append(dict(file=p, error=str(e)))
        except Exception as e:  # keep going: one bad file should not stop a batch
            errors.append(dict(file=p, error=repr(e)[:200]))
    if not runs:
        print("no runs analysed", *(f"{e['file']}: {e['error']}" for e in errors), sep="\n", file=sys.stderr)
        return 1
    os.makedirs(a.out, exist_ok=True)
    for name, rows in (("runs.csv", runs), ("steps.csv", steps)):
        with open(os.path.join(a.out, name), "w", newline="") as f:
            cols = list(rows[0]) if rows else ["run_id"]
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
    rep = _report(runs)
    rep["files_failed"] = errors
    rep["files_skipped_not_runs"] = [e["file"] for e in skipped]
    with open(os.path.join(a.out, "summary.json"), "w") as f:
        json.dump(rep, f, indent=2)

    print(f"runs: {rep['n_runs']}   steps: {rep['n_steps']}   wasted steps: {rep['n_wasted']} "
          f"({100 * rep['waste_rate_pooled']:.1f}%)   runs with any waste: {rep['runs_with_any_waste']}")
    if "wasted_output_share_mean" in rep:
        print(f"share of tool output that came from wasted steps (mean over runs): {100 * rep['wasted_output_share_mean']:.1f}%")
    print("by rule: " + ", ".join(f"{k} {v}" for k, v in rep["by_rule"].items()))
    for k in ("waste_rate_resolved", "waste_rate_unresolved"):
        if k in rep:
            print(f"{k}: {100 * rep[k]:.1f}%")
    print(f"most wasteful runs (of those with >= 10 steps):")
    for r in sorted((r for r in runs if r["n_steps"] >= 10), key=lambda r: -r["waste_rate"])[:a.top]:
        print(f"  {r['run_id']}: {r['n_wasted']}/{r['n_steps']} steps ({100 * r['waste_rate']:.0f}%)")
    if skipped:
        print(f"skipped {len(skipped)} JSON file(s) that are not trajectories (listed in summary.json)")
    if errors:
        print(f"{len(errors)} file(s) could not be read; see summary.json", file=sys.stderr)
    print(f"written: {a.out}/runs.csv, {a.out}/steps.csv, {a.out}/summary.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
