"""Watch the GPUs and model servers of an experiment: idle GPUs, dead or stalled servers, wrong answers.

    python scripts/monitor_gpus.py --run runs/n5_full --every 300          # every 5 minutes, forever
    python scripts/monitor_gpus.py --run runs/n5_full                      # one check (exit 2 if alerts)
    python scripts/monitor_gpus.py --run runs/n5_full --every 300 --restart-dead

Reads the servers from runs/servers/pids (written by serve_replicas.sh: "pid port gpus" per line)
or from --api-base. Each check:

  GPUs     nvidia-smi per GPU: utilization, memory, power, temperature; which server uses it.
  servers  /health; /metrics (vLLM or llama.cpp): requests running and waiting, KV cache use,
           prefix cache hit rate, generated tokens per second since the last check.
  canaries two fixed requests at temperature 0 per server: "What is 17*23?" must contain 391,
           and a bash tool request must come back as a tool call with a command. Latency is kept,
           and a server much slower than the others is flagged.
  run      with --run: jobs in progress per server (<run>/running/), and per server over the last
           hour of results.jsonl: jobs, resolve rate, error rate, model calls per job.

Alerts (exit code 2, and "alerts" in the output):
  gpu_idle        a GPU under --idle-util % for --idle-samples checks in a row while its server has
                  jobs in progress (or, without --run, at any time with --strict-idle)
  server_down     /health fails
  server_stalled  requests running but no new tokens since the last check
  wrong_output    a canary answer is wrong (no 391, no tool call)
  slow_server     canary latency over 3x the median of the servers (and over 10 s)
  bad_outcomes    a server's last-hour jobs: >= 3 jobs and over half end in errors, or its resolve rate
                  is 0 while the other servers resolve over 20%
  gpu_hot         over 87 C
  process_gone    the server's process id is no longer running

Each check is appended to <servers dir>/gpu_monitor.jsonl and the latest is written to
<servers dir>/gpu_status.json (which also carries what is needed to compare with the next check,
so separate one-shot runs from cron work too). --restart-dead restarts a server through
serve_replicas.sh restart <port> once it was down or wrong in two checks in a row.

Only the standard library is used. --nvidia-smi points at another binary (tests use a fake one).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = "openai/gpt-oss-20b"
TOOLS = [{"type": "function", "function": {"name": "bash", "description": "Run a shell command",
                                            "parameters": {"type": "object", "properties": {"command": {"type": "string"}},
                                                           "required": ["command"]}}}]


def http(url: str, body: dict | None = None, timeout: float = 30):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode()


def servers_from(args) -> list[dict]:
    if args.api_base:
        return [dict(base=b.strip(), port=int(re.search(r":(\d+)", b).group(1)), pid=None, gpus=[])
                for b in args.api_base.split(",") if b.strip()]
    pids = Path(args.servers_dir) / "pids"
    if not pids.exists():
        sys.exit(f"no {pids}: start servers with scripts/serve_replicas.sh, or pass --api-base")
    out = []
    for line in pids.read_text().split("\n"):
        f = line.split()
        if len(f) >= 3:
            out.append(dict(base=f"http://localhost:{f[1]}/v1", port=int(f[1]), pid=int(f[0]),
                            gpus=[int(g) for g in f[2].split(",") if g.strip()]))
    return out


def gpu_sample(nvsmi: str) -> list[dict]:
    q = "index,name,utilization.gpu,memory.used,memory.total,power.draw,temperature.gpu"
    try:
        txt = subprocess.run([nvsmi, f"--query-gpu={q}", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=30, check=True).stdout
    except Exception as e:  # noqa: BLE001
        return [dict(error=f"nvidia-smi failed: {e}")]
    out = []
    for line in txt.strip().split("\n"):
        f = [x.strip() for x in line.split(",")]
        if len(f) < 7:
            continue

        def num(x):
            try:
                return float(x)
            except ValueError:
                return None
        out.append(dict(index=int(f[0]), name=f[1], util=num(f[2]), mem_used=num(f[3]), mem_total=num(f[4]),
                        power=num(f[5]), temp=num(f[6])))
    return out


METRICS = {  # our name: (vLLM names..., llama.cpp names...)
    "running": ("vllm:num_requests_running", "llamacpp:requests_processing"),
    "waiting": ("vllm:num_requests_waiting", "llamacpp:requests_deferred"),
    "kv_usage": ("vllm:gpu_cache_usage_perc", "vllm:kv_cache_usage_perc", "llamacpp:kv_cache_usage_ratio"),
    "gen_tokens": ("vllm:generation_tokens_total", "llamacpp:tokens_predicted_total"),
    "prefix_hits": ("vllm:prefix_cache_hits_total", "vllm:gpu_prefix_cache_hits_total"),
    "prefix_queries": ("vllm:prefix_cache_queries_total", "vllm:gpu_prefix_cache_queries_total"),
}


def parse_metrics(txt: str) -> dict:
    vals: dict[str, float] = {}
    for line in txt.split("\n"):
        if not line or line[0] == "#":
            continue
        m = re.match(r"([a-zA-Z_:][\w:]*)(\{[^}]*\})?\s+([-\d.eE+naNinf]+)", line)
        if m:
            vals[m.group(1)] = vals.get(m.group(1), 0.0) + float(m.group(3))  # summed over labels
    out = {}
    for k, names in METRICS.items():
        for n in names:
            if n in vals:
                out[k] = vals[n]
                break
    return out


def canaries(base: str, timeout: float) -> dict:
    root = base[:-3] if base.endswith("/v1") else base
    r = dict(health=False)
    try:
        http(root + "/health", timeout=10)
        r["health"] = True
    except Exception as e:  # noqa: BLE001
        r["health_error"] = str(e)[:200]
        return r
    try:
        r["metrics"] = parse_metrics(http(root + "/metrics", timeout=10))
    except Exception:  # noqa: BLE001
        r["metrics"] = {}
    try:
        r["model"] = json.loads(http(base + "/models", timeout=10))["data"][0]["id"]
    except Exception:  # noqa: BLE001
        r["model"] = MODEL
    t0 = time.time()
    try:
        m = json.loads(http(base + "/chat/completions", dict(
            model=r["model"], temperature=0, seed=0, max_tokens=512,
            messages=[{"role": "user", "content": "What is 17*23? Reply with only the number."}]), timeout))
        content = m["choices"][0]["message"].get("content") or ""
        r["math_ok"] = "391" in content
        r["math_answer"] = content[-80:]
    except Exception as e:  # noqa: BLE001
        r["math_ok"], r["math_answer"] = False, f"request failed: {str(e)[:150]}"
    r["math_s"] = round(time.time() - t0, 2)
    t0 = time.time()
    try:
        m = json.loads(http(base + "/chat/completions", dict(
            model=r["model"], temperature=0, seed=0, max_tokens=512, tools=TOOLS,
            messages=[{"role": "user", "content": "List the files in the current directory using the bash tool."}]), timeout))
        tc = m["choices"][0]["message"].get("tool_calls") or []
        args = json.loads(tc[0]["function"]["arguments"]) if tc else {}
        r["tool_ok"] = bool(args.get("command"))
        r["tool_answer"] = (args.get("command") or "NO TOOL CALL")[:80]
    except Exception as e:  # noqa: BLE001
        r["tool_ok"], r["tool_answer"] = False, f"request failed: {str(e)[:150]}"
    r["tool_s"] = round(time.time() - t0, 2)
    return r


def run_activity(run: Path, window_s: float = 3600) -> dict:
    """Jobs in progress and last-hour outcomes, per server (api_base)."""
    act = dict(running={}, recent={}, n_running=0)
    for f in (run / "running").glob("*.json") if (run / "running").exists() else []:
        try:
            b = json.loads(f.read_text()).get("api_base")
        except Exception:  # noqa: BLE001
            continue
        act["running"][b] = act["running"].get(b, 0) + 1
        act["n_running"] += 1
    now = time.time()
    res = run / "results.jsonl"
    if res.exists():
        for line in res.read_text().split("\n"):
            try:
                row = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if now - row.get("finished_at", 0) > window_s:
                continue
            s = act["recent"].setdefault(row.get("api_base"), dict(n=0, resolved=0, errors=0, calls=0))
            s["n"] += 1
            s["resolved"] += bool(row.get("resolved"))
            s["errors"] += bool(row.get("error"))
            s["calls"] += row.get("n_calls", 0)
    return act


def check(args, state: dict) -> dict:
    now = time.time()
    servers = servers_from(args)
    gpus = gpu_sample(args.nvidia_smi)
    gpu_owner = {g: s["port"] for s in servers for g in s["gpus"]}
    act = run_activity(Path(args.run)) if args.run else None
    prev = state.get("servers", {})
    idle_runs = state.get("idle_runs", {})
    bad_runs = state.get("bad_runs", {})
    alerts = []
    srv = {}
    for s in servers:
        key = str(s["port"])
        c = canaries(s["base"], args.timeout)
        c.update(base=s["base"], gpus=s["gpus"], pid=s["pid"])
        if s["pid"] is not None:
            try:
                os.kill(s["pid"], 0)
                c["process_alive"] = True
            except OSError:
                c["process_alive"] = False
                alerts.append(dict(kind="process_gone", server=key, detail=f"pid {s['pid']} is not running"))
        mt = c.get("metrics", {})
        p = prev.get(key, {})
        if "gen_tokens" in mt and "gen_tokens" in p.get("metrics", {}) and p.get("t"):
            c["tok_per_s"] = round((mt["gen_tokens"] - p["metrics"]["gen_tokens"]) / max(now - p["t"], 1e-6), 1)
            # the canaries themselves generate a few tokens; a stall is near-zero progress with work queued
            if mt.get("running", 0) > 0 and p["metrics"].get("running", 0) > 0 and c["tok_per_s"] < 0.5:
                alerts.append(dict(kind="server_stalled", server=key,
                                   detail=f"{mt['running']:.0f} request(s) running, no new tokens since last check"))
        if mt.get("prefix_queries"):
            c["prefix_hit_rate"] = round(mt.get("prefix_hits", 0) / mt["prefix_queries"], 3)
        if act is not None:
            c["jobs_running"] = act["running"].get(s["base"], 0)
            c["last_hour"] = act["recent"].get(s["base"])
        c["t"] = now
        if not c["health"]:
            alerts.append(dict(kind="server_down", server=key, detail=c.get("health_error", "")))
        elif not (c.get("math_ok") and c.get("tool_ok")):
            alerts.append(dict(kind="wrong_output", server=key,
                               detail=f"17*23 -> {c.get('math_answer')!r}; tool call -> {c.get('tool_answer')!r}"))
        bad = (not c["health"]) or not (c.get("math_ok") and c.get("tool_ok"))
        bad_runs[key] = bad_runs.get(key, 0) + 1 if bad else 0
        srv[key] = c
    lat = {k: c["math_s"] + c["tool_s"] for k, c in srv.items() if c.get("health")}
    if len(lat) >= 2:
        med = statistics.median(lat.values())
        for k, v in lat.items():
            if v > 3 * med and v > 10:
                alerts.append(dict(kind="slow_server", server=k, detail=f"canaries took {v:.1f}s, median {med:.1f}s"))
    if act is not None:
        rates = {k: v["resolved"] / v["n"] for k, v in act["recent"].items() if v["n"] >= 3}
        for b, v in act["recent"].items():
            if v["n"] >= 3 and v["errors"] / v["n"] > 0.5:
                alerts.append(dict(kind="bad_outcomes", server=b, detail=f"{v['errors']} of {v['n']} jobs in the last hour ended in errors"))
            others = [r for k, r in rates.items() if k != b]
            if b in rates and rates[b] == 0 and v["n"] >= 5 and others and statistics.mean(others) > 0.2:
                alerts.append(dict(kind="bad_outcomes", server=b,
                                   detail=f"0 of {v['n']} resolved in the last hour; other servers {statistics.mean(others):.0%}"))
    for g in gpus:
        if "error" in g:
            alerts.append(dict(kind="nvidia_smi", detail=g["error"]))
            continue
        owner = gpu_owner.get(g["index"])
        g["server"] = owner
        busy = (srv.get(str(owner), {}).get("jobs_running", 0) > 0) if act is not None else args.strict_idle
        k = str(g["index"])
        idle_runs[k] = idle_runs.get(k, 0) + 1 if (g["util"] is not None and g["util"] < args.idle_util) else 0
        if busy and idle_runs[k] >= args.idle_samples:
            alerts.append(dict(kind="gpu_idle", gpu=g["index"], server=owner,
                               detail=f"utilization {g['util']:.0f}% for {idle_runs[k]} checks while its server has jobs"))
        if g["temp"] is not None and g["temp"] > 87:
            alerts.append(dict(kind="gpu_hot", gpu=g["index"], detail=f"{g['temp']:.0f} C"))
    restarted = []
    if args.restart_dead:
        for key, n in bad_runs.items():
            if n >= 2:
                r = subprocess.run(["bash", str(ROOT / "scripts" / "serve_replicas.sh"), "restart", key],
                                   capture_output=True, text=True, env=dict(os.environ, DIR=str(args.servers_dir)))
                restarted.append(dict(server=key, ok=r.returncode == 0, out=(r.stdout + r.stderr)[-300:]))
                bad_runs[key] = 0
    return dict(t=now, time=time.strftime("%Y-%m-%d %H:%M:%S"), gpus=gpus, servers=srv,
                jobs_running=act["n_running"] if act else None, alerts=alerts, restarted=restarted,
                idle_runs=idle_runs, bad_runs=bad_runs)


def show(st: dict):
    print(f"== {st['time']}  jobs in progress: {st['jobs_running']}")
    for g in st["gpus"]:
        if "error" not in g:
            print(f"  gpu {g['index']:>2} {g['name'][:22]:22} util {g['util'] or 0:5.0f}%  mem {g['mem_used'] or 0:6.0f}/"
                  f"{g['mem_total'] or 0:.0f} MiB  {g['power'] or 0:5.0f} W  {g['temp'] or 0:3.0f} C  server :{g.get('server')}")
    for k, c in st["servers"].items():
        mt = c.get("metrics", {})
        lh = c.get("last_hour") or {}
        print(f"  :{k} {'up' if c['health'] else 'DOWN':4} math={'ok' if c.get('math_ok') else 'BAD'} tool={'ok' if c.get('tool_ok') else 'BAD'}"
              f" {c.get('math_s', 0) + c.get('tool_s', 0):5.1f}s  run/wait {mt.get('running', '-')}/{mt.get('waiting', '-')}"
              f"  kv {mt.get('kv_usage', '-')}  prefix-hit {c.get('prefix_hit_rate', '-')}  tok/s {c.get('tok_per_s', '-')}"
              f"  jobs {c.get('jobs_running', '-')}  last hour {lh.get('n', 0)} jobs {lh.get('resolved', 0)} resolved {lh.get('errors', 0)} errors")
    for r in st["restarted"]:
        print(f"  RESTARTED :{r['server']} ok={r['ok']}")
    print("  alerts: " + ("none" if not st["alerts"] else ""))
    for a in st["alerts"]:
        print(f"    ALERT {a['kind']}: " + " ".join(f"{k}={v}" for k, v in a.items() if k != "kind"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--run", help="experiment output folder (enables job-aware idle checks and outcomes)")
    ap.add_argument("--servers-dir", default=str(ROOT / "runs" / "servers"))
    ap.add_argument("--api-base", help="comma list, instead of <servers dir>/pids")
    ap.add_argument("--nvidia-smi", default="nvidia-smi")
    ap.add_argument("--every", type=float, default=0, help="seconds between checks; 0 = one check")
    ap.add_argument("--idle-util", type=float, default=5)
    ap.add_argument("--idle-samples", type=int, default=3)
    ap.add_argument("--strict-idle", action="store_true", help="without --run, call any idle GPU an alert")
    ap.add_argument("--timeout", type=float, default=120, help="seconds per canary request")
    ap.add_argument("--restart-dead", action="store_true")
    args = ap.parse_args()
    d = Path(args.servers_dir)
    d.mkdir(parents=True, exist_ok=True)
    status = d / "gpu_status.json"
    while True:
        try:
            state = json.loads(status.read_text())
        except Exception:  # noqa: BLE001
            state = {}
        st = check(args, state)
        show(st)
        status.write_text(json.dumps(st, indent=1))
        with open(d / "gpu_monitor.jsonl", "a") as f:
            f.write(json.dumps({k: v for k, v in st.items() if k not in ("idle_runs", "bad_runs")}) + "\n")
        if not args.every:
            sys.exit(2 if st["alerts"] else 0)
        time.sleep(args.every)


if __name__ == "__main__":
    main()
