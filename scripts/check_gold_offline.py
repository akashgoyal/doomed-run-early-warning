"""Gold-patch check for the experiment tasks on the machine that will run them (offline-safe).

For every task: the published gold patch must resolve it and an empty patch must not. Tasks that
fail either check are excluded by this pre-specified rule (e.g. tests that need the internet).
Never pulls or removes images; every image must already be loaded.

    uv run --offline python scripts/check_gold_offline.py runs/gold_check [--tasks all|dev|test|a,b] [--workers 8]

Writes <out>/gold_check.jsonl (one line per task, resumable) and <out>/tasks_ok.txt, a task list for
run_experiment.py --tasks @<out>/tasks_ok.txt.
"""
import argparse
import concurrent.futures as cf
import json
import os
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))
from drw.rebench_eval import evaluate  # noqa: E402
from run_experiment import load_tasks  # noqa: E402

LOCK = threading.Lock()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--tasks", default="all")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    from analyze import split_of
    tasks = load_tasks(str(ROOT / "data"))
    ids = (list(tasks.index) if a.tasks == "all" else [i for i in tasks.index if split_of(i) == a.tasks]
           if a.tasks in ("dev", "test") else a.tasks.split(","))
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    log = out / "gold_check.jsonl"
    done = {}
    if log.exists():
        for line in log.read_text().splitlines():
            try:
                r = json.loads(line)
                done[r["task"]] = r
            except json.JSONDecodeError:
                pass
    missing = [i for i in ids if subprocess.run(["docker", "image", "inspect", tasks.loc[i, "docker_image"]],
                                                capture_output=True).returncode != 0]
    if missing:
        sys.exit(f"{len(missing)} task image(s) not loaded, e.g. {tasks.loc[missing[0], 'docker_image']}")

    def check(tid):
        t = tasks.loc[tid].to_dict()
        g, e = evaluate(t, t["patch"]), evaluate(t, "")
        r = dict(task=tid, gold_resolved=bool(g.get("resolved")), empty_resolved=bool(e.get("resolved")),
                 gold_f2p=f"{g.get('f2p_passed')}/{g.get('f2p_total')}", gold_p2p=f"{g.get('p2p_passed')}/{g.get('p2p_total')}",
                 error=(g.get("error") or "")[:300])
        r["ok"] = r["gold_resolved"] and not r["empty_resolved"]
        with LOCK:
            with open(log, "a") as f:
                f.write(json.dumps(r) + "\n")
        print(("ok    " if r["ok"] else "FAIL  ") + tid + ("" if r["ok"] else f"  gold {r['gold_f2p']} f2p, {r['gold_p2p']} p2p; empty resolved={r['empty_resolved']}"), flush=True)
        return r

    todo = [i for i in ids if i not in done]
    with cf.ThreadPoolExecutor(a.workers) as ex:
        for r in ex.map(check, todo):
            done[r["task"]] = r
    ok = [i for i in ids if done[i]["ok"]]
    (out / "tasks_ok.txt").write_text("\n".join(ok) + "\n")
    print(f"{len(ok)}/{len(ids)} tasks pass the gold check; list in {out / 'tasks_ok.txt'}")


if __name__ == "__main__":
    main()
