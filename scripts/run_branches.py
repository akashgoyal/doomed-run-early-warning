"""E3 branch runner (docs/novelty_plan.md): continue recorded control runs from their state at k.

Reads a plan from scripts/e3_plan.py (<out>/plan.jsonl, one row per branch job) and runs each job:
a fresh sandbox, the source run's first k calls replayed (drw.branching.BranchAgent, with the
fidelity check), then the control agent from call k + 1 with the branch's own seed, scored as usual.

Same machinery as scripts/run_experiment.py (servers, task pinning, image cache, infrastructure
retries, graceful stop, resume): each finished job appends one row to <out>/results.jsonl and writes
<out>/trajs/<task>/r<run>-k<k>-b<b>.traj.json. Finished jobs are skipped on restart. Jobs run in
plan order, task by task, so a stopped campaign leaves whole groups.

Usage (on the pod, through office/e3.sh):
  python scripts/run_branches.py --out runs/e3_20b --model hosted_vllm/openai/gpt-oss-20b \
      --api-base $(cat runs/servers/api_bases.txt) --workers 4 --jobs-per-task 3 --offline
  # smoke test without an LLM (scripted continuation that submits):
  python scripts/run_branches.py --out runs/e3_smoke --smoke
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import fcntl
import json
import os
import shutil
import signal
import sys
import threading
import time
import traceback
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run_experiment as rx  # noqa: E402  (sets up sys.path, litellm env and the shared machinery)

from drw import sandbox  # noqa: E402
from drw.branching import BranchAgent  # noqa: E402
from drw.rebench_eval import evaluate  # noqa: E402
from minisweagent.models import get_model  # noqa: E402

LOCK = threading.Lock()


def key(r: dict) -> tuple:
    return (r["task"], int(r["run"]), int(r["k"]), int(r["b"]))


def smoke_model(task: dict):
    """Scripted continuation: apply the gold patch and submit."""
    from minisweagent.models.test_models import DeterministicModel, make_toolcall_output
    cmds = ["cat <<'EOF' > /tmp/gold.patch\n" + task["patch"] + "EOF\ngit apply /tmp/gold.patch && git status --short",
            "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && git add -A && git diff --cached -- . ':(exclude)*.orig'"]
    outs = []
    for i, c in enumerate(cmds):
        tc = [{"id": f"call_b{i}", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": c})}}]
        outs.append(make_toolcall_output(f"branch step {i}", tc, [{"command": c, "tool_call_id": f"call_b{i}"}]))
    return DeterministicModel(outputs=outs, model_name="smoke", cost_per_call=0.0)


def branch_job(job: dict, task: dict, args, config: dict, api_base: str | None) -> dict:
    out = Path(args.out)
    traj = out / "trajs" / job["task"] / f"r{job['run']}-k{job['k']}-b{job['b']}.traj.json"
    agent_cfg = {**config["agent"], "arm": "control", "output_path": traj, "cost_limit": 0}
    env_cfg = {k: v for k, v in config["environment"].items() if k != "environment_class"}
    t0 = time.time()
    agent, info, err, env = None, {}, "", None
    try:
        recorded = json.loads((Path(args.source) / job["src_traj"]).read_text())["messages"]
        env = sandbox.make_agent_env(task["docker_image"], **env_cfg)
        if args.smoke:
            model = smoke_model(task)
        else:
            mcfg = dict(config["model"])
            mcfg.update(model_name=args.model, cost_tracking="ignore_errors")
            mk = dict(mcfg.get("model_kwargs") or {})
            mk.update(api_base=api_base, seed=int(job["seed"]), temperature=args.temperature, timeout=args.request_timeout)
            mcfg["model_kwargs"] = mk
            mcfg.setdefault("model_class", "drw.parse_tolerant_model.ParseTolerantModel")
            model = get_model(config=mcfg)
        agent = BranchAgent(model, env, recorded=recorded, k=int(job["k"]), **agent_cfg)
        info = agent.run(task["problem_statement"])
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}"
    finally:
        try:
            env and env.cleanup()
        except Exception:  # noqa: BLE001
            pass
    patch = info.get("submission") or ""
    ev = evaluate(task, patch) if patch.strip() else dict(resolved=False, error="empty submission")
    msgs = agent.messages if agent else []
    new = [m for m in msgs if not (m.get("extra") or {}).get("replayed")]
    usage = [((m.get("extra") or {}).get("response") or {}).get("usage") or {} for m in new
             if m.get("role") == "assistant" or isinstance((m.get("extra") or {}).get("response"), dict)]
    drw = [m["extra"]["drw"] for m in msgs if (m.get("extra") or {}).get("drw")]
    return dict(task=job["task"], run=int(job["run"]), k=int(job["k"]), b=int(job["b"]), seed=int(job["seed"]),
                src_resolved=job["src_resolved"], resolved=bool(ev.get("resolved")),
                exit_status=info.get("exit_status", "") or ("Error" if err else ""), error=err or ev.get("error", ""),
                faithful=bool(agent and agent.faithful), fidelity=agent.fidelity if agent else None,
                n_calls=agent.n_calls if agent else 0, n_steps=len(drw),
                n_wasted=sum(bool(d["flags"]) and d["flags"] != ["redundant_view_pf"] for d in drw),
                new_prompt_tokens=sum(u.get("prompt_tokens") or 0 for u in usage),
                new_completion_tokens=sum(u.get("completion_tokens") or 0 for u in usage),
                f2p=f"{ev.get('f2p_passed')}/{ev.get('f2p_total')}", wall_s=round(time.time() - t0, 1),
                api_base="smoke" if args.smoke else api_base, finished_at=round(time.time(), 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="campaign folder holding plan.jsonl (from e3_plan.py)")
    ap.add_argument("--source", default=None, help="source run folder (default: plan's source_dir)")
    ap.add_argument("--data", default=str(rx.ROOT / "data"))
    ap.add_argument("--model", default="hosted_vllm/openai/gpt-oss-20b")
    ap.add_argument("--api-base", default="http://localhost:8000/v1")
    ap.add_argument("--temperature", type=float, default=1.0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--jobs-per-task", type=int, default=3)
    ap.add_argument("--max-jobs", type=int, default=0, help="run only the first N plan rows (0 = all)")
    ap.add_argument("--request-timeout", type=float, default=900)
    ap.add_argument("--infra-backoff", type=float, default=60)
    ap.add_argument("--bench-s", type=float, default=600)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--smoke", action="store_true")
    args = ap.parse_args()
    out = Path(args.out)
    meta = json.loads((out / "plan_meta.json").read_text())
    args.source = args.source or meta["source_dir"]
    plan = [json.loads(ln) for ln in (out / "plan.jsonl").read_text().splitlines() if ln.strip()]
    if args.max_jobs:
        plan = plan[: args.max_jobs]
    rx.OFFLINE = args.offline
    tasks = rx.load_tasks(args.data)
    config = yaml.safe_load(rx.CONFIG.read_text())
    res_path = out / "results.jsonl"
    rx.LOG_PATH = out / "runner.log"
    lock_f = open(out / ".runner.lock", "w")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(f"another runner is already using {out}")
    lock_f.write(str(os.getpid()))  # office/start.sh stop reads it to ask this runner to finish its jobs
    lock_f.flush()
    done = set()
    if res_path.exists():
        for ln in res_path.read_text().splitlines():
            try:
                done.add(key(json.loads(ln)))
            except (json.JSONDecodeError, KeyError):
                continue
    todo_jobs = [j for j in plan if key(j) not in done]
    order = list(dict.fromkeys(j["task"] for j in todo_jobs))
    by_task = {t: [j for j in todo_jobs if j["task"] == t] for t in order}
    rx.cleanup_stale_containers()
    bases = [b.strip() for b in args.api_base.split(",") if b.strip()]
    router = rx.Router(bases, bench_s=args.bench_s)
    rx.log(f"E3 branches: {len(done)} of {len(plan)} jobs finished, {len(todo_jobs)} to do over {len(order)} task(s); "
           f"workers {args.workers} x jobs-per-task {args.jobs_per_task}; source {args.source}")
    (out / "run_config.json").write_text(json.dumps(dict(vars(args), n_jobs=len(plan), started_at=time.time(),
                                                         servers={} if args.smoke else {b: rx.server_fingerprint(b) for b in router.weight}), indent=1))
    running = out / "running"
    shutil.rmtree(running, ignore_errors=True)
    running.mkdir()
    images = rx.ImageCache(workers=1)
    stop = rx.STOP

    def on_signal(signum, _frame):
        if not stop.is_set():
            stop.set()
            rx.log(f"signal {signum}: no new jobs; running jobs finish and are recorded. Signal again to quit now.")
        else:
            rx.cleanup_stale_containers()
            os._exit(130)

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    def one_job(job, task, slot):
        arm = f"k{job['k']}b{job['b']}"
        marker = running / f"{job['task']}__{arm}-{job['run']}.json"
        for attempt in range(4):
            if stop.is_set():
                return
            base = slot["base"]
            marker.write_text(json.dumps(dict(task=job["task"], arm=arm, run=job["run"], api_base=base, started_at=time.time())))
            row = branch_job(job, task, args, config, None if args.smoke else base)
            if not rx.is_infra_error(row):
                break
            with LOCK:
                with open(out / "infra_errors.jsonl", "a") as f:
                    f.write(json.dumps(row) + "\n")
            rx.log(f"infrastructure error on {job['task']} {arm}-{job['run']} via {base} (try {attempt + 1}/4), not recorded")
            if not args.smoke:
                router.bench(base)
                with slot["lock"]:
                    if slot["base"] == base:
                        router.release(base)
                        slot["base"] = router.acquire(avoid=base)
            time.sleep(args.infra_backoff * 2 ** attempt)
        else:
            rx.log("infrastructure keeps failing; stopping. Rerun the same command to resume.")
            stop.set()
            marker.unlink(missing_ok=True)
            return
        with LOCK:
            with open(res_path, "a") as f:
                f.write(json.dumps(row, default=str) + "\n")
                f.flush()
                os.fsync(f.fileno())
        marker.unlink(missing_ok=True)
        rx.log(f"done {job['task']} r{job['run']} k{job['k']} b{job['b']}: resolved={row['resolved']} faithful={row['faithful']} "
               f"calls={row['n_calls']} {row['wall_s']:.0f}s{' error=' + row['error'][:80] if row['error'] else ''}")

    def do_task(tid):
        if stop.is_set():
            return
        task = tasks.loc[tid].to_dict()
        try:
            images.get(task["docker_image"]).result()
        except Exception as e:  # noqa: BLE001
            rx.log(f"cannot get image for {tid}: {e}; skipped this round")
            return
        slot = dict(base=router.acquire(), lock=threading.Lock())
        try:
            with cf.ThreadPoolExecutor(max(args.jobs_per_task, 1)) as jx:
                list(jx.map(lambda j: one_job(j, task, slot), by_task[tid]))
        finally:
            router.release(slot["base"])

    with cf.ThreadPoolExecutor(args.workers) as ex:
        list(ex.map(do_task, order))
    n = 0
    if res_path.exists():
        n = sum(1 for ln in res_path.read_text().splitlines() if ln.strip())
    rx.log(f"E3 finished: {n} of {len(plan)} jobs recorded" + ("" if n >= len(plan) else " (rerun to continue)"))


if __name__ == "__main__":
    main()
