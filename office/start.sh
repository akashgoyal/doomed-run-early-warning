#!/usr/bin/env bash
# One command for the whole GPU experiment on the office machine. Settings: office/config.env.
#
#   bash office/start.sh            # start, or resume after a crash / reboot / stop (same command)
#   bash office/start.sh status     # progress, servers, monitor alerts
#   bash office/start.sh stop       # graceful: running jobs finish and are saved; servers keep running
#   bash office/start.sh stop-all   # also stop the model servers
#   bash office/start.sh logs       # follow the log
#
# Steps (each is skipped once done; rerunning continues where it stopped):
#   1 setup     load the offline bundle once (task images, .venv, llama-server, converter)
#   2 checks    GPUs, Docker, disk, task images
#   3 servers   start gpt-oss-20b servers (weights from MODEL_DIR, converted to GGUF once) and test them
#   4 gold      gold patch resolves each task, empty patch does not -> task list
#   5 pilot     20 dev tasks x 2 x 2; stops if control resolves < 15% (switch rule, your decision)
#   6 main      confirmatory run, with the experiment and GPU monitors in the background
#   7 analysis  arm comparison, once, after all jobs are in
# It runs in the background (nohup), so closing the terminal does not stop it.
# Everything is logged to runs/office/start.log; step markers are in runs/office/state/.
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(cd "$HERE/.." && pwd); cd "$ROOT"
CONFIG=${CONFIG:-$HERE/config.env}
# shellcheck disable=SC1090
source "$CONFIG"
W=runs/office; ST=$W/state; LOG=$W/start.log; mkdir -p "$ST"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 LITELLM_LOCAL_MODEL_COST_MAP=True UV_OFFLINE=1
export ENGINE MODEL_DIR GPU_GROUPS LLAMA_PARALLEL LLAMA_EXTRA
[ -z "${LLAMA_BIN:-}" ] && [ -n "${BUNDLE:-}" ] && [ -x "$BUNDLE/llama/llama-server" ] && LLAMA_BIN=$BUNDLE/llama/llama-server
[ -n "${LLAMA_BIN:-}" ] && export LLAMA_BIN
[ -n "${BUNDLE:-}" ] && [ -d "$BUNDLE/python" ] && export UV_PYTHON_INSTALL_DIR=$BUNDLE/python
UV=$(command -v uv || echo "${BUNDLE:-}/python/uv")
PY() { "$UV" run --offline python "$@"; }

log() { echo "$(date '+%F %T') $*"; }
done_step() { [ -f "$ST/$1.done" ]; }
mark() { date '+%F %T' > "$ST/$1.done"; log "step $1 done"; }
die() {
  if [ -f "$W/stop_requested" ]; then rm -f "$W/stop_requested"; log "stopped on request ($*). Resume: bash office/start.sh"; exit 1; fi
  log "STOPPED: $*"; log "fix it, then run: bash office/start.sh   (finished steps are kept)"; exit 1
}
servers_up() {
  local b; [ -f runs/servers/api_bases.txt ] || return 1
  for b in $(tr , ' ' < runs/servers/api_bases.txt); do curl -sf -m 5 "${b%/v1}/health" > /dev/null || return 1; done
}
bases() { if [ -n "${API_BASES:-}" ]; then echo "$API_BASES"; else cat runs/servers/api_bases.txt; fi; }
runner_pid() { cat "$1/.runner.lock" 2>/dev/null; }

monitors_start() {
  monitors_stop
  nohup "$UV" run --offline python scripts/monitor_experiment.py "$OUT" --every 900 --recheck 3 >> "$W/monitor_experiment.log" 2>&1 &
  echo $! > "$W/monitor_experiment.pid"
  local gm=(--run "$OUT" --every 300); [ -n "${API_BASES:-}" ] && gm+=(--api-base "$API_BASES") || gm+=(--restart-dead)
  nohup python3 scripts/monitor_gpus.py "${gm[@]}" >> "$W/monitor_gpus.log" 2>&1 &
  echo $! > "$W/monitor_gpus.pid"
  log "monitors running: $W/monitor_experiment.log, $W/monitor_gpus.log"
}
monitors_stop() { local f; for f in "$W"/monitor_*.pid; do [ -f "$f" ] && kill "$(cat "$f")" 2>/dev/null; rm -f "$f"; done; }

run_steps() {
  rm -f "$W/stop_requested"; log "=== start (config $CONFIG) ==="
  # 1 setup
  if ! done_step setup; then
    if [ -n "${BUNDLE:-}" ]; then
      [ -d "$BUNDLE" ] || die "BUNDLE=$BUNDLE not found (set it in office/config.env, or empty if already set up)"
      bash scripts/offline_bundle.sh load "$BUNDLE" || die "loading the bundle failed"
    fi
    [ -x .venv/bin/python ] || die "no .venv: set BUNDLE in office/config.env"
    mark setup
  fi
  # 2 checks (every start)
  if [ -z "${API_BASES:-}" ]; then
    nvidia-smi --query-gpu=index,name,memory.total,memory.used --format=csv,noheader || die "nvidia-smi failed: no GPU driver?"
  fi
  docker info > /dev/null 2>&1 || die "Docker is not running or not usable by this user"
  local root free; root=$(docker info -f '{{.DockerRootDir}}'); free=$(df -BG --output=avail "$root" | tail -1 | tr -dc 0-9)
  log "Docker folder $root: ${free} GB free"
  [ "$free" -ge "${MIN_FREE_GB:-30}" ] || die "under ${MIN_FREE_GB:-30} GB free under $root"
  # 3 servers (every start: reuse if healthy)
  if [ -n "${API_BASES:-}" ]; then
    log "using servers from API_BASES: $API_BASES"
  elif servers_up; then
    log "servers already up: $(cat runs/servers/api_bases.txt)"
  else
    log "starting servers on GPU groups: $GPU_GROUPS (first start converts the weights to GGUF, ~5-15 min)"
    bash scripts/serve_replicas.sh start "$GPU_GROUPS" || die "a server failed its check; see runs/servers/server_*.log"
  fi
  # 4 gold
  if ! done_step gold; then
    log "gold-patch check on this machine..."
    PY scripts/check_gold_offline.py "$GOLD_OUT" --tasks "$GOLD_TASKS" --workers "$GOLD_WORKERS" || die "gold check failed"
    [ -s "$GOLD_OUT/tasks_ok.txt" ] || die "no task passed the gold check"
    log "tasks passing: $(wc -l < "$GOLD_OUT/tasks_ok.txt")"
    mark gold
  fi
  local common=(--offline --api-base "$(bases)" --workers "$WORKERS" --jobs-per-task "$JOBS_PER_TASK")
  # 5 pilot
  if ! done_step pilot; then
    log "pilot: $PILOT_TASKS, $PILOT_LIMIT tasks x $PILOT_RUNS runs x 2 arms -> $PILOT_OUT"
    PY scripts/run_experiment.py --out "$PILOT_OUT" --tasks "$PILOT_TASKS" --limit-tasks "$PILOT_LIMIT" \
       --runs "$PILOT_RUNS" "${common[@]}" || die "pilot runner exited with an error"
    local n; n=$(PY -c "import sys;sys.path.insert(0,'scripts');from run_experiment import read_done;from pathlib import Path;print(len(read_done(Path('$PILOT_OUT/results.jsonl'))))" 2>/dev/null | tail -1)
    local want=$((PILOT_LIMIT * PILOT_RUNS * 2))
    [ "${n:-0}" -ge "$want" ] || die "pilot has $n of $want jobs (stopped early); rerun to continue"
    local rate; rate=$(python3 -c "
import json
r=[json.loads(l) for l in open('$PILOT_OUT/results.jsonl') if l.strip()]
c=[x for x in r if x.get('arm')=='control']
print(sum(bool(x.get('resolved')) for x in c)/max(len(c),1))" 2>/dev/null || echo 0)
    log "pilot control resolve rate: $rate (threshold $PILOT_MIN_RESOLVE)"
    if python3 -c "import sys;sys.exit(0 if $rate < $PILOT_MIN_RESOLVE else 1)"; then
      die "switch rule triggered: control resolves under $PILOT_MIN_RESOLVE with gpt-oss-20b. The pre-registered plan is to switch to Qwen3.6-35B-A3B (docs/decisions.md). Decide; after changing the model, set a new PILOT_OUT in office/config.env and rerun."
    fi
    mark pilot
  fi
  # 6 main
  if ! done_step main; then
    monitors_start
    log "confirmatory run: tasks from $GOLD_OUT/tasks_ok.txt x $MAIN_RUNS runs x 2 arms -> $OUT"
    PY scripts/run_experiment.py --out "$OUT" --tasks "@$GOLD_OUT/tasks_ok.txt" --runs "$MAIN_RUNS" "${common[@]}"
    local rc=$?
    local n want; n=$(PY -c "import sys;sys.path.insert(0,'scripts');from run_experiment import read_done;from pathlib import Path;print(len(read_done(Path('$OUT/results.jsonl'))))" 2>/dev/null | tail -1)
    want=$(( $(wc -l < "$GOLD_OUT/tasks_ok.txt") * MAIN_RUNS * 2 ))
    monitors_stop
    [ "$rc" = 0 ] && [ "${n:-0}" -ge "$want" ] || die "main run has $n of $want jobs (runner exit $rc); rerun to continue"
    mark main
  fi
  # 7 analysis
  if ! done_step analysis; then
    PY scripts/analyze_experiment.py "$OUT" "$OUT/analysis.json" || die "analysis failed"
    mark analysis
  fi
  log "=== all steps done. Results: $OUT/results.jsonl, analysis: $OUT/analysis.json ==="
}

status() {
  echo "steps done: $(ls "$ST" 2>/dev/null | sed 's/.done//' | tr '\n' ' ')"
  local p; p=$(cat "$W/start.pid" 2>/dev/null); if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then echo "start.sh running (pid $p)"; else echo "start.sh not running"; fi
  for d in "$PILOT_OUT" "$OUT"; do
    [ -f "$d/results.jsonl" ] && echo "$d: $(grep -c . "$d/results.jsonl") jobs recorded; last: $(tail -1 "$d/runner.log" 2>/dev/null)"
  done
  [ -f "$OUT/results.jsonl" ] && PY scripts/monitor_experiment.py "$OUT" 2>/dev/null | grep -v UV_
  python3 scripts/monitor_gpus.py ${API_BASES:+--api-base "$API_BASES"} ${OUT:+--run "$OUT"} 2>/dev/null | tail -25
  echo "log: $LOG"
}

stop_run() {
  local d p; touch "$W/stop_requested"
  for d in "$OUT" "$PILOT_OUT"; do
    p=$(runner_pid "$d"); [ -n "$p" ] && kill -0 "$p" 2>/dev/null && { kill -TERM "$p"; log "asked runner $p ($d) to finish its running jobs and stop"; }
  done
  p=$(cat "$W/start.pid" 2>/dev/null); [ -n "$p" ] && kill -0 "$p" 2>/dev/null && log "start.sh (pid $p) exits when the runner has stopped"
  monitors_stop
}

case "${1:-start}" in
  start)
    p=$(cat "$W/start.pid" 2>/dev/null)
    if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then echo "already running (pid $p). bash office/start.sh status | logs | stop"; exit 0; fi
    if [ "${2:-}" = "--foreground" ]; then echo $$ > "$W/start.pid"; run_steps 2>&1 | tee -a "$LOG"; exit "${PIPESTATUS[0]}"; fi
    nohup bash "$0" start --foreground > /dev/null 2>&1 < /dev/null &
    sleep 3; p=$(cat "$W/start.pid" 2>/dev/null)
    if [ -z "$p" ] || ! kill -0 "$p" 2>/dev/null; then echo "stopped right away:"; tail -4 "$LOG"; exit 1; fi
    echo "started in the background (pid $p). Log: $LOG"
    echo "  bash office/start.sh logs     # follow    |  bash office/start.sh status   |  bash office/start.sh stop" ;;
  status) status ;;
  logs) tail -n 50 -f "$LOG" ;;
  stop) stop_run ;;
  stop-all) stop_run; bash scripts/serve_replicas.sh stop ;;
  *) echo "usage: bash office/start.sh [start|status|logs|stop|stop-all]"; exit 1 ;;
esac
