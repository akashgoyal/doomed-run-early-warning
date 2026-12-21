"""Run the waste-intervention experiment on SWE-rebench Python tasks with mini-SWE-agent.

Each job is (task, arm, run). The agent is `drw.interventions.WasteAwareAgent` with the stock
mini-SWE-agent SWE-bench config (tool calls, step limit 250, 60 s per command). Arms differ only
in `arm` ("control" logs detector flags; "intervene" changes what the model sees). The model is
served by vLLM (OpenAI-compatible API) through litellm.

Common random numbers: the sampling seed depends on (task, run) only, so both arms of a pair
start from the same seed and stay identical until the first intervention, if serving is
deterministic.

Each finished job appends one JSON line to <out>/results.jsonl and writes the trajectory to
<out>/trajs/<task>/<arm>-<run>.traj.json. Finished jobs are skipped on restart.

Usage:
  uv run python scripts/run_experiment.py --out runs/exp1 --tasks all --runs 5 \
      --model hosted_vllm/openai/gpt-oss-20b --api-base http://localhost:8000/v1 --workers 8
  # several model servers (e.g. one per GPU or GPU pair, started by scripts/serve_replicas.sh):
  uv run python scripts/run_experiment.py --out runs/exp1 --tasks all --runs 5 \
      --api-base http://localhost:8000/v1,http://localhost:8001/v1,http://localhost:8002/v1 \
      --workers 12 --jobs-per-task 2 --prefetch 3 --prune-images

Scheduling: each task is pinned to one server for all its jobs (5 runs x 2 arms), so the server's
prefix cache reuses the shared system and task prompt, and every call of a run hits the same
server's cache. A task goes to the server with the fewest active tasks; list a server twice to
give it twice the share. Task images are pulled ahead in the background (--prefetch). Jobs in
progress are marked in <out>/running/ for scripts/monitor_experiment.py. Model answers are never
cached: every attempt is an independent sample.
  # office / air-gapped machine: everything was loaded from the offline bundle (scripts/offline_bundle.sh)
  uv run --offline python scripts/run_experiment.py --out runs/exp1 --tasks all --runs 5 --offline \
      --api-base $(cat runs/servers/api_bases.txt) --workers 16 --jobs-per-task 2
  # smoke test without an LLM (scripted actions, one task):
  uv run python scripts/run_experiment.py --out runs/smoke --tasks tox-dev__tox-3904 --runs 1 --smoke
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import glob
import hashlib
import json
import os
import shutil
import signal
import fcntl
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

import pandas as pd
import yaml

# litellm otherwise fetches its model price table from GitHub on import; the experiment needs no prices
os.environ.setdefault("LITELLM_LOCAL_MODEL_COST_MAP", "True")
# a dead server should fail over in minutes, not after 10 retries (mini-swe-agent's default)
os.environ.setdefault("MSWEA_MODEL_RETRY_STOP_AFTER_ATTEMPT", "5")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import minisweagent  # noqa: E402
from drw import sandbox  # noqa: E402  Docker, or udocker where there is no Docker daemon
from minisweagent.models import get_model  # noqa: E402

from drw.interventions import WasteAwareAgent  # noqa: E402
from drw.rebench_eval import evaluate  # noqa: E402

CONFIG = Path(minisweagent.__file__).parent / "config" / "benchmarks" / "swebench.yaml"
LOCK = threading.Lock()


def load_tasks(data: str) -> pd.DataFrame:
    t = pd.concat([pd.read_parquet(f) for f in glob.glob(os.path.join(data, "rebench_tasks", "*.parquet"))])
    t = t.drop_duplicates("instance_id").set_index("instance_id")
    ids = sorted(set(pd.read_parquet(os.path.join(data, "rebench_runs.parquet")).instance_id))
    return t.loc[ids]


def seed_of(task: str, run: int) -> int:
    return int(hashlib.sha256(f"{task}:{run}".encode()).hexdigest(), 16) % (2**31)


class Router:
    """Pin each task to one model server: the least loaded healthy one, weighted by how often it is listed.

    A server that produces an infrastructure error is benched for `bench_s` seconds; new tasks and
    retries go to the other servers meanwhile. If every server is benched, the least recently
    benched one is used. All state is guarded by one lock.
    """

    def __init__(self, bases: list[str], bench_s: float = 600):
        self.weight = {b: bases.count(b) for b in dict.fromkeys(bases)}
        self.active = {b: 0 for b in self.weight}
        self.benched = {b: 0.0 for b in self.weight}
        self.bench_s = bench_s
        self.lock = threading.Lock()

    def _healthy(self):
        now = time.time()
        ok = [b for b in self.weight if self.benched[b] <= now]
        return ok or [min(self.weight, key=lambda b: self.benched[b])]

    def acquire(self, avoid: str | None = None) -> str:
        with self.lock:
            cand = [b for b in self._healthy() if b != avoid] or self._healthy()
            b = min(cand, key=lambda x: (self.active[x] / self.weight[x], list(self.weight).index(x)))
            self.active[b] += 1
            return b

    def release(self, b: str):
        with self.lock:
            self.active[b] -= 1

    def bench(self, b: str):
        with self.lock:
            self.benched[b] = time.time() + self.bench_s

    def status(self) -> dict:
        with self.lock:
            now = time.time()
            return {b: dict(active=self.active[b], benched_for_s=max(0, round(self.benched[b] - now))) for b in self.weight}


LOG_PATH: Path | None = None
LOG_LOCK = threading.Lock()


def log(msg: str):
    """Timestamped line to stdout and <out>/runner.log (thread-safe)."""
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    with LOG_LOCK:
        print(line, flush=True)
        if LOG_PATH:
            with open(LOG_PATH, "a") as f:
                f.write(line + "\n")


class ImageCache:
    """Pull task images once, a few tasks ahead of use, in a small background pool."""

    def __init__(self, workers: int = 2):
        self.pool = cf.ThreadPoolExecutor(max(workers, 1))
        self.futs: dict[str, cf.Future] = {}
        self.lock = threading.Lock()

    def get(self, image: str) -> cf.Future:
        with self.lock:
            f = self.futs.get(image)
            if f is None or (f.done() and f.exception() is not None):
                f = self.futs[image] = self.pool.submit(pull, image)
            return f

    def forget(self, image: str):
        with self.lock:
            self.futs.pop(image, None)


def have_image(image: str) -> bool:
    return sandbox.have_image(image)


def server_fingerprint(base: str) -> dict:
    """What the server says it serves, recorded in run_config.json (model id, max length, owner)."""
    import urllib.request
    try:
        with urllib.request.urlopen(base.rstrip("/") + "/models", timeout=10) as r:
            return json.loads(r.read())
    except Exception as e:  # noqa: BLE001
        return {"error": repr(e)[:200]}


OFFLINE = False  # set by --offline: never contact a registry; every image must already be loaded


def pull(image: str, tries: int = 6):
    if have_image(image):
        return
    if OFFLINE:
        raise RuntimeError(f"docker pull failed for {image}: not loaded and --offline is set (load the image bundle first)")
    err = ""
    for k in range(tries):
        ok, err = sandbox.pull_image(image)
        if ok:
            return
        wait = 60 * (k + 1) if "429" in err or "Too Many Requests" in err else 10 * (k + 1)
        time.sleep(wait)
    raise RuntimeError(f"docker pull failed for {image}: {err}")


def smoke_model(task: dict):
    """Scripted run: read a file twice (the second read is an exact repeat), apply the gold patch, submit."""
    from minisweagent.models.test_models import DeterministicModel, make_toolcall_output

    f = task["patch"].split("diff --git a/")[1].split()[0]
    cmds = [f"head -n 40 {f}", f"head -n 40 {f}", "cat <<'EOF' > /tmp/gold.patch\n" + task["patch"] + "EOF\ngit apply /tmp/gold.patch && git status --short",
            "echo COMPLETE_TASK_AND_SUBMIT_FINAL_OUTPUT && git add -A && git diff --cached -- . ':(exclude)*.orig'"]
    outs = []
    for i, c in enumerate(cmds):
        tc = [{"id": f"call_{i}", "type": "function", "function": {"name": "bash", "arguments": json.dumps({"command": c})}}]
        outs.append(make_toolcall_output(f"step {i}", tc, [{"command": c, "tool_call_id": f"call_{i}"}]))
    return DeterministicModel(outputs=outs, model_name="smoke", cost_per_call=0.0)


# Failures of the machinery rather than of the agent: model server down or overloaded, Docker gone.
# A job that hits one is not recorded, so a restart reruns it (its seed is fixed, so the rerun is the
# same draw). A context-window overflow is an agent outcome and is recorded as usual.
INFRA_ERRORS = ("APIConnectionError", "ServiceUnavailableError", "InternalServerError", "BadGatewayError",
                "RateLimitError", "Timeout", "ConnectionError", "ConnectionRefused", "Cannot connect to the Docker daemon",
                "docker pull failed", "No such container", "sandbox start failed", "Connection reset", "Server disconnected")
STOP = threading.Event()


def is_infra_error(row: dict) -> bool:
    err = row.get("error") or ""
    return bool(err) and "ContextWindowExceeded" not in err and any(k in err for k in INFRA_ERRORS)


def cleanup_stale_containers():
    """Remove sandboxes left behind by a run that was killed (agent sandboxes and evaluation sandboxes)."""
    n = sandbox.cleanup_stale()
    if n:
        print(f"removed {n} sandbox(es) left by an earlier, interrupted run", flush=True)


def read_done(res_path: Path) -> set:
    done = set()
    if res_path.exists():
        text = res_path.read_text()
        if text and not text.endswith("\n"):  # a write cut off by a crash: end that line so new rows start clean
            with open(res_path, "a") as f:
                f.write("\n")
        for line in text.splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:  # a line cut short by a hard kill: that job reruns
                continue
            done.add((r["task"], r["arm"], r["run"]))
    return done


def run_job(task_id: str, task: dict, arm: str, run: int, args, config: dict, api_base: str | None = None) -> dict:
    out = Path(args.out)
    traj = out / "trajs" / task_id / f"{arm}-{run}.traj.json"
    agent_cfg = {**config["agent"], "arm": arm, "output_path": traj, "cost_limit": 0}
    env_cfg = {k: v for k, v in config["environment"].items() if k != "environment_class"}
    env = sandbox.make_agent_env(task["docker_image"], **env_cfg)
    if args.smoke:
        model = smoke_model(task)
    else:
        mcfg = dict(config["model"])
        mcfg.update(model_name=args.model, cost_tracking="ignore_errors")
        mk = dict(mcfg.get("model_kwargs") or {})
        mk.update(api_base=api_base or args.api_base, seed=seed_of(task_id, run), temperature=args.temperature,
                  timeout=args.request_timeout)
        mk.pop("parallel_tool_calls", None) if args.no_parallel_tools else None
        mcfg["model_kwargs"] = mk
        # llama.cpp's "reply does not fit the tool-call format" error is a format error in the run,
        # not a server failure (docs/decisions.md 2026-12-21)
        mcfg.setdefault("model_class", "drw.parse_tolerant_model.ParseTolerantModel")
        model = get_model(config=mcfg)
    t0 = time.time()
    agent, info, err = None, {}, ""
    try:
        agent = WasteAwareAgent(model, env, **agent_cfg)
        info = agent.run(task["problem_statement"])
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}"
    finally:
        try:
            env.cleanup()
        except Exception:  # noqa: BLE001
            pass
    patch = info.get("submission") or ""
    ev = evaluate(task, patch) if patch.strip() else dict(resolved=False, error="empty submission")
    msgs = agent.messages if agent else []
    usage = [m.get("extra", {}).get("response", {}).get("usage") or {} for m in msgs if m.get("role") == "assistant"]
    drw = [m.get("extra", {}).get("drw") for m in msgs if m.get("extra", {}).get("drw")]
    return dict(task=task_id, arm=arm, run=run, seed=seed_of(task_id, run), resolved=bool(ev.get("resolved")),
                exit_status=info.get("exit_status", "") or ("Error" if err else ""), error=err or ev.get("error", ""),
                n_calls=agent.n_calls if agent else 0, n_steps=len(drw),
                n_wasted=sum(bool(d["flags"]) and d["flags"] != ["redundant_view_pf"] for d in drw),
                n_intervened=sum(bool(d.get("intervention")) for d in drw),
                n_server_parse_errors=sum(bool(m.get("extra", {}).get("server_parse_error")) for m in msgs),
                parse_policy=getattr(model, "policy", "resample_then_drop"),
                prompt_tokens=sum(u.get("prompt_tokens") or 0 for u in usage),
                completion_tokens=sum(u.get("completion_tokens") or 0 for u in usage),
                true_obs_chars=sum(d.get("true_chars", 0) for d in drw),
                shown_obs_chars=sum(d.get("shown_chars", 0) for d in drw),
                f2p=f"{ev.get('f2p_passed')}/{ev.get('f2p_total')}", wall_s=round(time.time() - t0, 1),
                api_base="smoke" if args.smoke else (api_base or args.api_base), finished_at=round(time.time(), 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--data", default=str(ROOT / "data"))
    ap.add_argument("--tasks", default="all", help="'all', 'dev', 'test', a comma list, or @file")
    ap.add_argument("--limit-tasks", type=int, default=0)
    ap.add_argument("--arms", default="control,intervene")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--infra-backoff", type=float, default=60, help="seconds before retrying after a server/Docker failure (doubles each try)")
    ap.add_argument("--model", default="hosted_vllm/openai/gpt-oss-20b")
    ap.add_argument("--api-base", default="http://localhost:8000/v1")
    ap.add_argument("--temperature", type=float, default=1.0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--no-parallel-tools", action="store_true")
    ap.add_argument("--prune-images", action="store_true", help="remove a task's image once its jobs are done")
    ap.add_argument("--jobs-per-task", type=int, default=1, help="jobs of one task run at the same time (same server)")
    ap.add_argument("--prefetch", type=int, default=2, help="pull this many upcoming task images ahead of use")
    ap.add_argument("--request-timeout", type=float, default=900, help="seconds before one model call counts as failed")
    ap.add_argument("--bench-s", type=float, default=600, help="seconds a failing server gets no new work")
    ap.add_argument("--snapshot-min", type=float, default=30, help="copy results.jsonl to <out>/snapshots every N minutes")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--offline", action="store_true",
                    help="no downloads: check that every task image is loaded before starting, never pull, keep images")
    args = ap.parse_args()
    global OFFLINE
    OFFLINE = args.offline
    if args.offline and args.prune_images:
        print("--offline: ignoring --prune-images (a removed image could not be fetched again)", flush=True)
        args.prune_images = False

    from analyze import split_of
    tasks = load_tasks(args.data)
    if args.tasks in ("dev", "test"):
        ids = [i for i in tasks.index if split_of(i) == args.tasks]
    elif args.tasks == "all":
        ids = list(tasks.index)
    elif args.tasks.startswith("@"):
        ids = [x.strip() for x in open(args.tasks[1:]) if x.strip()]
    else:
        ids = args.tasks.split(",")
    unknown = [i for i in ids if i not in tasks.index]
    if unknown:
        sys.exit(f"not among the {len(tasks)} experiment tasks: {', '.join(unknown[:5])}")
    if args.limit_tasks:
        ids = ids[: args.limit_tasks]
    if args.offline:
        missing = sorted({tasks.loc[i, "docker_image"] for i in ids if not have_image(tasks.loc[i, "docker_image"])})
        if missing:
            sys.exit(f"--offline: {len(missing)} task image(s) not loaded, e.g. {missing[0]}. "
                     "Run scripts/offline_bundle.sh load first.")
        print(f"--offline: all {len(ids)} task images are loaded", flush=True)
    config = yaml.safe_load(CONFIG.read_text())
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    res_path = out / "results.jsonl"
    global LOG_PATH
    LOG_PATH = out / "runner.log"
    lock_f = open(out / ".runner.lock", "w")
    try:  # one runner per output folder: two would run the same jobs twice
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit(f"another run_experiment.py is already using {out} (lock {out / '.runner.lock'})")
    lock_f.write(str(os.getpid()))
    lock_f.flush()
    done = read_done(res_path)
    cleanup_stale_containers()
    bases = [b.strip() for b in args.api_base.split(",") if b.strip()]
    router = Router(bases, bench_s=args.bench_s)
    todo = [tid for tid in ids if any((tid, a, r) not in done for r in range(args.runs) for a in args.arms.split(","))]
    n_jobs = len(ids) * args.runs * len(args.arms.split(","))
    log(f"start pid {os.getpid()}: {len(done)} of {n_jobs} jobs already finished, {len(todo)} task(s) to do, "
        f"{len(router.weight)} server(s), workers {args.workers} x jobs-per-task {args.jobs_per_task}")
    cfg = dict(vars(args), mini_swe_agent=minisweagent.__version__, n_tasks=len(ids), task_ids=ids, started_at=time.time(),
               servers={} if args.smoke else {b: server_fingerprint(b) for b in router.weight})
    (out / "run_config.json").write_text(json.dumps(cfg, indent=1))
    with open(out / "run_history.jsonl", "a") as f:  # every start, so restarts and changed settings stay visible
        f.write(json.dumps(dict(started_at=cfg["started_at"], pid=os.getpid(), done_before=len(done),
                                argv=sys.argv[1:], servers=cfg["servers"])) + "\n")
    running = out / "running"
    shutil.rmtree(running, ignore_errors=True)  # markers of jobs killed by an earlier crash: those jobs rerun
    running.mkdir()
    # udocker pulls one image at a time (shared layers); Docker may pull two
    images = ImageCache(workers=min(args.prefetch, 2) if args.prefetch and sandbox.backend() == "docker" else 1)
    log(f"sandbox: {sandbox.backend()}")
    pos = {tid: k for k, tid in enumerate(todo)}
    (out / "snapshots").mkdir(exist_ok=True)

    def take_snapshot():
        if res_path.exists():
            with LOCK:  # no row is half-written while copying
                shutil.copy2(res_path, out / "snapshots" / time.strftime("results-%Y%m%d-%H%M.jsonl"))
            for old in sorted((out / "snapshots").glob("results-*.jsonl"))[:-48]:
                old.unlink()
        (out / "router.json").write_text(json.dumps(router.status(), indent=1))

    def snapshot():
        while not STOP.wait(args.snapshot_min * 60):
            take_snapshot()

    if args.snapshot_min > 0:
        threading.Thread(target=snapshot, daemon=True).start()

    def on_signal(signum, _frame):
        if not STOP.is_set():
            STOP.set()
            log(f"signal {signum}: no new jobs will start; running jobs finish and are recorded. Signal again to quit now.")
        else:
            log("second signal: quitting now; jobs in progress will rerun on resume")
            cleanup_stale_containers()
            os._exit(130)

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    def one_job(tid, task, a, r, slot):
        marker = running / f"{tid}__{a}-{r}.json"
        for attempt in range(4):
            if STOP.is_set():
                return
            base = slot["base"]
            marker.write_text(json.dumps(dict(task=tid, arm=a, run=r, api_base=base, started_at=time.time())))
            row = run_job(tid, task, a, r, args, config, api_base=base)
            if not is_infra_error(row):
                break
            with LOCK:
                with open(out / "infra_errors.jsonl", "a") as f:
                    f.write(json.dumps(row) + "\n")
            log(f"infrastructure error on {tid} {a}-{r} via {base} (try {attempt + 1}/4), not recorded: {' '.join(row['error'].split())[:200]}")
            if not args.smoke:
                router.bench(base)
                with slot["lock"]:  # move the whole task to a healthy server (once per failure)
                    if slot["base"] == base:
                        router.release(base)
                        slot["base"] = router.acquire(avoid=base)
                        log(f"task {tid} moved from {base} to {slot['base']}")
            time.sleep(args.infra_backoff * 2 ** attempt)
        else:
            log("infrastructure keeps failing on every server; stopping. Fix it and rerun the same command to resume.")
            STOP.set()
            marker.unlink(missing_ok=True)
            return
        with LOCK:
            with open(res_path, "a") as f:
                f.write(json.dumps(row) + "\n")
                f.flush()
                os.fsync(f.fileno())
        marker.unlink(missing_ok=True)
        log(f"done {tid} {a}-{r} via {row['api_base']}: resolved={row['resolved']} steps={row['n_steps']} "
            f"calls={row['n_calls']} {row['wall_s']:.0f}s{' error=' + row['error'][:80] if row['error'] else ''}")

    def do_task(tid):
        if STOP.is_set():
            return
        task = tasks.loc[tid].to_dict()
        jobs = [(a, r) for r in range(args.runs) for a in args.arms.split(",") if (tid, a, r) not in done]
        for nxt in todo[pos[tid] + 1: pos[tid] + 1 + args.prefetch]:  # pull ahead while this task runs
            images.get(tasks.loc[nxt, "docker_image"])
        try:
            images.get(task["docker_image"]).result()
        except Exception as e:  # noqa: BLE001
            log(f"cannot get image for {tid}: {e}; task skipped this round (rerun to retry)")
            return
        slot = dict(base=router.acquire(), lock=threading.Lock())
        try:
            with cf.ThreadPoolExecutor(max(args.jobs_per_task, 1)) as jx:
                list(jx.map(lambda ar: one_job(tid, task, ar[0], ar[1], slot), jobs))
        finally:
            router.release(slot["base"])
        if args.prune_images and not STOP.is_set():
            sandbox.remove_image(task["docker_image"])
            images.forget(task["docker_image"])

    with cf.ThreadPoolExecutor(args.workers) as ex:
        list(ex.map(do_task, todo))
    take_snapshot()
    n_done = len(read_done(res_path))
    log(f"finished: {n_done} of {n_jobs} jobs recorded" + ("" if n_done >= n_jobs else " (rerun the same command to continue)"))
    STOP.set()


if __name__ == "__main__":
    main()
