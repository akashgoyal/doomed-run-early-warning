"""Health and integrity monitor for a running (or finished) intervention experiment.

Blind by design: it reports pooled numbers and per-server numbers, never intervene vs control
(arm counts only, to check balance). The arm comparison is made once, at the end, by the
pre-registered scripts/analyze_experiment.py.

    uv run python scripts/monitor_experiment.py runs/exp1                 # one report
    uv run python scripts/monitor_experiment.py runs/exp1 --every 900     # repeat every 15 min
    uv run python scripts/monitor_experiment.py runs/exp1 --recheck 5     # also re-test 5 random patches

Writes <run>/monitor.json and prints a summary. Exit code 2 when an alert fires (for cron/CI).
Checks:
  progress   finished / expected jobs, rate over the last hour, ETA, jobs running, stuck jobs
  infra      infrastructure errors (not recorded as runs) in the last hour
  sanity     pooled resolve rate, empty submissions, exit statuses, error rows
  servers    per server: runs, resolve rate, empty-submission rate, mean steps; outliers flagged
  pairing    (task, run) groups with one arm finished and the other neither finished nor running
  integrity  unreadable lines, duplicate jobs, missing or unreadable trajectories, step counts in the
             trajectory that differ from the logged ones, zero-token runs
  recheck    (optional) re-test recorded patches in a fresh container; disagreement = flaky tests
"""
import argparse
import json
import math
import os
import random
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))


def load_rows(path: Path):
    rows, bad = [], 0
    if path.exists():
        for line in path.read_text().splitlines():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                bad += 1
    return rows, bad


def rate(rows, key, value=True):
    return round(sum(r.get(key) == value for r in rows) / len(rows), 3) if rows else None


def two_prop_z(k1, n1, k2, n2):
    p = (k1 + k2) / (n1 + n2)
    se = math.sqrt(p * (1 - p) * (1 / n1 + 1 / n2)) if 0 < p < 1 else 0
    return 0.0 if se == 0 else (k1 / n1 - k2 / n2) / se


def report(run: Path, stuck_min: float, recheck: int) -> dict:
    cfg = json.loads((run / "run_config.json").read_text()) if (run / "run_config.json").exists() else {}
    rows, bad = load_rows(run / "results.jsonl")
    infra, _ = load_rows(run / "infra_errors.jsonl")
    now = time.time()
    arms = (cfg.get("arms") or "control,intervene").split(",")
    expected = cfg.get("n_tasks", 0) * cfg.get("runs", 0) * len(arms)
    keys = [(r["task"], r["arm"], r["run"]) for r in rows]
    done = set(keys)
    running = []
    for m in (run / "running").glob("*.json") if (run / "running").exists() else []:
        try:
            running.append(json.loads(m.read_text()))
        except (json.JSONDecodeError, OSError):
            pass
    recent = [r for r in rows if r.get("finished_at", 0) > now - 3600]
    per_hour = len(recent)
    left = max(expected - len(done), 0)
    alerts = []

    # progress
    stuck = [m for m in running if now - m["started_at"] > stuck_min * 60]
    if stuck:
        alerts.append(f"{len(stuck)} job(s) running longer than {stuck_min:.0f} min: "
                      + ", ".join(f"{m['task']} {m['arm']}-{m['run']}" for m in stuck[:5]))
    progress = dict(finished=len(done), expected=expected, running=len(running), per_hour_last_hour=per_hour,
                    eta_hours=round(left / per_hour, 1) if per_hour else None,
                    by_arm=dict(Counter(k[1] for k in done)))

    # infrastructure
    infra_recent = [r for r in infra if r.get("finished_at", 0) > now - 3600]
    if len(infra_recent) >= 5:
        alerts.append(f"{len(infra_recent)} infrastructure errors in the last hour (model server or Docker)")

    # pooled sanity (never split by arm)
    empty = [r for r in rows if "empty submission" in (r.get("error") or "")]
    errs = [r for r in rows if r.get("error") and "empty submission" not in r["error"]]
    sanity = dict(resolve_rate=rate(rows, "resolved"), empty_submission_rate=round(len(empty) / len(rows), 3) if rows else None,
                  error_rows=len(errs), exit_status=dict(Counter(r.get("exit_status") or "?" for r in rows).most_common(8)),
                  mean_steps=round(sum(r.get("n_steps", 0) for r in rows) / len(rows), 1) if rows else None)
    if len(rows) >= 20 and len(empty) / len(rows) > 0.5:
        alerts.append(f"{len(empty)}/{len(rows)} runs submitted nothing: check the chat template and tool-call parser")
    if len(rows) >= 20 and len(errs) / len(rows) > 0.2:
        alerts.append(f"{len(errs)}/{len(rows)} runs ended with an error: see results.jsonl 'error'")

    # servers
    by = defaultdict(list)
    for r in rows:
        by[r.get("api_base", "?")].append(r)
    servers = {b: dict(runs=len(v), resolve_rate=rate(v, "resolved"),
                       empty_rate=round(sum("empty submission" in (r.get("error") or "") for r in v) / len(v), 3),
                       mean_steps=round(sum(r.get("n_steps", 0) for r in v) / len(v), 1)) for b, v in by.items()}
    if len(by) > 1:
        for b, v in by.items():
            rest = [r for c, w in by.items() if c != b for r in w]
            if len(v) >= 30 and len(rest) >= 30:
                for key in ("resolved",):
                    z = two_prop_z(sum(r[key] for r in v), len(v), sum(r[key] for r in rest), len(rest))
                    if abs(z) > 3.3:  # p < 0.001
                        alerts.append(f"server {b} differs from the others on {key} (z = {z:.1f}): check its model and template")
                ze = two_prop_z(sum("empty submission" in (r.get("error") or "") for r in v), len(v),
                                sum("empty submission" in (r.get("error") or "") for r in rest), len(rest))
                if abs(ze) > 3.3:
                    alerts.append(f"server {b} differs from the others on empty submissions (z = {ze:.1f})")

    # pairing
    run_keys = {(m["task"], m["arm"], m["run"]) for m in running}
    groups = defaultdict(set)
    for t, a, r in done:
        groups[(t, r)].add(a)
    unpaired = [g for g, a in groups.items() if len(a) < len(arms)
                and not any((g[0], x, g[1]) in run_keys for x in arms if x not in a)]

    # integrity
    dup = [k for k, n in Counter(keys).items() if n > 1]
    missing, unreadable, mismatch = [], [], []
    for r in rows:
        p = run / "trajs" / r["task"] / f"{r['arm']}-{r['run']}.traj.json"
        if not p.exists():
            missing.append(str(p.relative_to(run)))
            continue
        try:
            msgs = json.loads(p.read_text()).get("messages", [])
        except (json.JSONDecodeError, OSError):
            unreadable.append(str(p.relative_to(run)))
            continue
        n = sum(1 for m in msgs if (m.get("extra") or {}).get("drw"))
        if n != r.get("n_steps"):
            mismatch.append(f"{r['task']} {r['arm']}-{r['run']}: trajectory {n} vs logged {r.get('n_steps')}")
    zero_tok = [r for r in rows if r.get("api_base") != "smoke" and r.get("n_calls", 0) > 0 and not r.get("prompt_tokens")]
    integrity = dict(unreadable_lines=bad, duplicate_jobs=len(dup), missing_trajectories=len(missing),
                     unreadable_trajectories=len(unreadable), step_count_mismatch=len(mismatch), zero_token_runs=len(zero_tok))
    for k, v in integrity.items():
        if v and k != "unreadable_lines":
            alerts.append(f"integrity: {k} = {v}")
    if bad > 1:
        alerts.append(f"integrity: {bad} unreadable lines in results.jsonl (one is expected after a hard kill)")

    out = dict(time=time.strftime("%Y-%m-%d %H:%M:%S"), progress=progress, infra_errors_last_hour=len(infra_recent),
               sanity=sanity, servers=servers, unpaired_groups=len(unpaired), integrity=integrity,
               examples=dict(stuck=stuck[:5], mismatch=mismatch[:5], missing=missing[:5], duplicates=dup[:5]))

    if recheck and rows:
        from drw.rebench_eval import evaluate
        sys.path.insert(0, str(ROOT / "scripts"))
        from run_experiment import load_tasks
        tasks = load_tasks(str(ROOT / "data"))
        rng = random.Random(int(now))
        agree, checked = 0, []
        for r in rng.sample([r for r in rows if not r.get("error")], min(recheck, len(rows))):
            traj = json.loads((run / "trajs" / r["task"] / f"{r['arm']}-{r['run']}.traj.json").read_text())
            patch = (traj.get("info") or {}).get("submission") or ""
            ev = evaluate(tasks.loc[r["task"]].to_dict(), patch)
            same = bool(ev.get("resolved")) == bool(r["resolved"])
            agree += same
            checked.append(dict(task=r["task"], arm_run=f"{r['arm']}-{r['run']}", logged=r["resolved"], retest=bool(ev.get("resolved"))))
        out["recheck"] = dict(checked=len(checked), agree=agree, details=checked)
        if agree < len(checked):
            alerts.append(f"recheck: {len(checked) - agree}/{len(checked)} patches scored differently on a second test run (flaky tests)")

    out["alerts"] = alerts
    (run / "monitor.json").write_text(json.dumps(out, indent=1))
    return out


def show(o):
    p, s = o["progress"], o["sanity"]
    print(f"[{o['time']}] finished {p['finished']}/{p['expected']}  running {p['running']}  "
          f"last hour {p['per_hour_last_hour']}/h  ETA {p['eta_hours']} h  by arm {p['by_arm']}")
    print(f"  pooled: resolve {s['resolve_rate']}  empty submissions {s['empty_submission_rate']}  error rows {s['error_rows']}  "
          f"mean steps {s['mean_steps']}  exits {s['exit_status']}")
    for b, v in o["servers"].items():
        print(f"  server {b}: {v}")
    print(f"  infra errors last hour {o['infra_errors_last_hour']}  unpaired groups {o['unpaired_groups']}  integrity {o['integrity']}")
    if "recheck" in o:
        print(f"  recheck: {o['recheck']['agree']}/{o['recheck']['checked']} agree")
    print("  ALERTS:\n   - " + "\n   - ".join(o["alerts"]) if o["alerts"] else "  no alerts")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--every", type=float, default=0, help="repeat every N seconds")
    ap.add_argument("--stuck-min", type=float, default=120)
    ap.add_argument("--recheck", type=int, default=0)
    a = ap.parse_args()
    while True:
        o = report(Path(a.run), a.stuck_min, a.recheck)
        show(o)
        if not a.every:
            return 2 if o["alerts"] else 0
        time.sleep(a.every)


if __name__ == "__main__":
    sys.exit(main())
