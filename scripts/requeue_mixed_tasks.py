"""Requeue the tasks that would otherwise mix two parse-error rules (docs/decisions.md 2026-12-21).

Rows recorded before the switch have no `parse_policy` field (old rule: resample silently, then drop
the run). A task whose jobs are all recorded under the old rule stays as it is. A task with some but
not all of its jobs recorded would end up with both rules, so its old rows are moved to
results.removed.jsonl and its trajectories to trajs_removed/, and the runner reruns the whole task
under the new rule. Nothing is deleted. Run it only while the runner is stopped.

Usage: python scripts/requeue_mixed_tasks.py --out runs/exp1 [--apply]
"""
import argparse
import json
import shutil
import time
from collections import defaultdict
from pathlib import Path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--apply", action="store_true", help="make the change (default: only report it)")
    args = ap.parse_args()
    out = Path(args.out)
    res = out / "results.jsonl"
    cfg = json.loads((out / "run_config.json").read_text())
    n_per_task = cfg["runs"] * len(cfg["arms"].split(","))
    lock = out / ".runner.lock"
    if lock.exists():
        import fcntl
        with open(lock) as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise SystemExit("the runner is still running on this folder: wait for it to stop")
    lines = [ln for ln in res.read_text().splitlines() if ln.strip()]
    rows = []
    for ln in lines:
        try:
            rows.append(json.loads(ln))
        except json.JSONDecodeError:
            rows.append(None)
    by_task = defaultdict(list)
    for r in rows:
        if r:
            by_task[r["task"]].append(r)
    mixed = sorted(t for t, rs in by_task.items()
                   if any("parse_policy" not in r for r in rs)
                   and len({(r["arm"], r["run"]) for r in rs}) < n_per_task)
    n_rows = sum(len(by_task[t]) for t in mixed)
    print(f"{len(by_task)} task(s) with rows; {sum(len({(r['arm'], r['run']) for r in rs}) == n_per_task for rs in by_task.values())} "
          f"complete; {len(mixed)} part-done under the old rule ({n_rows} rows): {', '.join(mixed) or '-'}")
    if not args.apply or not mixed:
        print("nothing changed" + ("" if args.apply else " (add --apply to requeue them)"))
        return
    stamp = time.strftime("%Y%m%d-%H%M%S")
    shutil.copy2(res, out / f"results.before-requeue-{stamp}.jsonl")
    keep, moved = [], []
    for ln, r in zip(lines, rows):
        (moved if r and r["task"] in mixed else keep).append(ln)
    with open(out / "results.removed.jsonl", "a") as f:
        for ln in moved:
            f.write(json.dumps({**json.loads(ln), "requeued_at": stamp}) + "\n")
    tmp = res.with_suffix(".tmp")
    tmp.write_text("".join(ln + "\n" for ln in keep))
    tmp.replace(res)
    for t in mixed:
        src = out / "trajs" / t
        if src.exists():
            dst = out / "trajs_removed" / stamp / t
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
    print(f"requeued {len(mixed)} task(s): {len(moved)} rows moved to results.removed.jsonl, "
          f"backup results.before-requeue-{stamp}.jsonl; {len(keep)} rows kept")


if __name__ == "__main__":
    main()
