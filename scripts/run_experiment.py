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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

import minisweagent  # noqa: E402
from minisweagent.environments.docker import DockerEnvironment  # noqa: E402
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
    """Pin each task to one model server: the least loaded, weighted by how often it is listed."""

    def __init__(self, bases: list[str]):
        self.weight = {b: bases.count(b) for b in dict.fromkeys(bases)}
        self.active = {b: 0 for b in self.weight}
        self.lock = threading.Lock()

    def acquire(self) -> str:
        with self.lock:
            b = min(self.weight, key=lambda x: (self.active[x] / self.weight[x], list(self.weight).index(x)))
            self.active[b] += 1
            return b

    def release(self, b: str):
        with self.lock:
            self.active[b] -= 1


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
    return subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode == 0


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
    for k in range(tries):
        r = subprocess.run(["docker", "pull", "-q", image], capture_output=True, text=True)
        if r.returncode == 0:
            return
        wait = 60 * (k + 1) if "429" in r.stderr or "Too Many Requests" in r.stderr else 10 * (k + 1)
        time.sleep(wait)
    raise RuntimeError(f"docker pull failed for {image}: {r.stderr[-300:]}")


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
                "docker pull failed", "No such container", "Connection reset", "Server disconnected")
STOP = threading.Event()


def is_infra_error(row: dict) -> bool:
    err = row.get("error") or ""
    return bool(err) and "ContextWindowExceeded" not in err and any(k in err for k in INFRA_ERRORS)


def cleanup_stale_containers():
    """Remove containers left behind by a run that was killed (agent sandboxes and evaluation containers)."""
    out = subprocess.run(["docker", "ps", "-a", "--format", "{{.ID}} {{.Names}} {{.Image}}"], capture_output=True, text=True).stdout
    stale = [l.split()[0] for l in out.splitlines()
             if l.split()[1].startswith(("minisweagent-", "drw-eval-")) or l.split()[2].startswith("swerebench/sweb.eval")]
    if stale:
        subprocess.run(["docker", "rm", "-f", *stale], capture_output=True)
        print(f"removed {len(stale)} container(s) left by an earlier, interrupted run", flush=True)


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
    env = DockerEnvironment(image=task["docker_image"], **env_cfg)
    if args.smoke:
        model = smoke_model(task)
    else:
        mcfg = dict(config["model"])
        mcfg.update(model_name=args.model, cost_tracking="ignore_errors")
        mk = dict(mcfg.get("model_kwargs") or {})
        mk.update(api_base=api_base or args.api_base, seed=seed_of(task_id, run), temperature=args.temperature)
        mk.pop("parallel_tool_calls", None) if args.no_parallel_tools else None
        mcfg["model_kwargs"] = mk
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
    done = read_done(res_path)
    cleanup_stale_containers()
    print(f"{len(done)} job(s) already finished; resuming", flush=True)
    bases = [b.strip() for b in args.api_base.split(",") if b.strip()]
    router = Router(bases)
    (out / "run_config.json").write_text(json.dumps(dict(
        vars(args), mini_swe_agent=minisweagent.__version__, n_tasks=len(ids), task_ids=ids, started_at=time.time(),
        servers={} if args.smoke else {b: server_fingerprint(b) for b in router.weight}), indent=1))
    running = out / "running"
    shutil.rmtree(running, ignore_errors=True)  # markers of jobs killed by an earlier crash: those jobs rerun
    running.mkdir()
    images = ImageCache(workers=min(args.prefetch, 2) if args.prefetch else 1)
    todo = [tid for tid in ids if any((tid, a, r) not in done for r in range(args.runs) for a in args.arms.split(","))]
    pos = {tid: k for k, tid in enumerate(todo)}

    def one_job(tid, task, a, r, base):
        marker = running / f"{tid}__{a}-{r}.json"
        for attempt in range(4):
            if STOP.is_set():
                return
            marker.write_text(json.dumps(dict(task=tid, arm=a, run=r, api_base=base, started_at=time.time())))
            row = run_job(tid, task, a, r, args, config, api_base=base)
            if not is_infra_error(row):
                break
            with LOCK:
                with open(out / "infra_errors.jsonl", "a") as f:
                    f.write(json.dumps(row) + "\n")
            print(f"infrastructure error on {tid} {a}-{r} via {base} (try {attempt + 1}/4); not recorded: {row['error'][:200]}", flush=True)
            time.sleep(args.infra_backoff * 2 ** attempt)
        else:
            print("infrastructure keeps failing; stopping. Fix it and rerun the same command to resume.", flush=True)
            STOP.set()
            marker.unlink(missing_ok=True)
            return
        with LOCK:
            with open(res_path, "a") as f:
                f.write(json.dumps(row) + "\n")
                f.flush()
                os.fsync(f.fileno())
        marker.unlink(missing_ok=True)
        print(json.dumps(row)[:300], flush=True)

    def do_task(tid):
        if STOP.is_set():
            return
        task = tasks.loc[tid].to_dict()
        jobs = [(a, r) for r in range(args.runs) for a in args.arms.split(",") if (tid, a, r) not in done]
        for nxt in todo[pos[tid] + 1: pos[tid] + 1 + args.prefetch]:  # pull ahead while this task runs
            images.get(tasks.loc[nxt, "docker_image"])
        images.get(task["docker_image"]).result()
        base = router.acquire()
        try:
            with cf.ThreadPoolExecutor(max(args.jobs_per_task, 1)) as jx:
                list(jx.map(lambda ar: one_job(tid, task, ar[0], ar[1], base), jobs))
        finally:
            router.release(base)
        if args.prune_images and not STOP.is_set():
            subprocess.run(["docker", "rmi", "-f", task["docker_image"]], capture_output=True)
            images.forget(task["docker_image"])

    with cf.ThreadPoolExecutor(args.workers) as ex:
        list(ex.map(do_task, todo))


if __name__ == "__main__":
    main()
