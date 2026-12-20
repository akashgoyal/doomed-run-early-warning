#!/usr/bin/env bash
# One command for the whole GPU experiment on the office machine. Settings: office/config.env.
#
#   bash office/start.sh            # start, or resume after a crash / reboot / stop (same command)
#   bash office/start.sh status     # progress, servers, monitor alerts
#   bash office/start.sh stop       # graceful: running jobs finish and are saved; servers keep running
#   bash office/start.sh stop-all   # also stop the model servers
#   bash office/start.sh logs       # follow the log
#   bash office/start.sh check      # what is ready and what is missing (changes nothing)
#
# Steps (each is skipped once done; rerunning continues where it stopped):
#   1 setup     with BUNDLE: load the offline bundle once. Without: install Python packages, build
#               llama-server for this machine, pull task images (needs internet)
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
# Two modes: BUNDLE set = offline (everything from the bundle, never downloads);
# BUNDLE empty = online (Python packages, task images and llama-server are fetched or built here).
export LITELLM_LOCAL_MODEL_COST_MAP=True
if [ -n "${BUNDLE:-}" ]; then
  MODE=offline; OFF=(--offline); export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 UV_OFFLINE=1
else
  MODE=online; OFF=()
fi
export ENGINE MODEL_DIR GPU_GROUPS LLAMA_PARALLEL LLAMA_EXTRA
if [ -z "${LLAMA_BIN:-}" ]; then
  if [ -n "${BUNDLE:-}" ] && [ -x "$BUNDLE/llama/llama-server" ]; then LLAMA_BIN=$BUNDLE/llama/llama-server
  elif [ -x runs/llama/llama-server ]; then LLAMA_BIN=$ROOT/runs/llama/llama-server
  elif command -v llama-server > /dev/null; then LLAMA_BIN=$(command -v llama-server); fi
fi
[ -n "${LLAMA_BIN:-}" ] && export LLAMA_BIN
[ -n "${BUNDLE:-}" ] && [ -d "$BUNDLE/python" ] && export UV_PYTHON_INSTALL_DIR=$BUNDLE/python
export PATH="$HOME/.local/bin:$PATH"
UV=$(command -v uv || echo "${BUNDLE:-}/python/uv")
PY() { "$UV" run "${OFF[@]}" python "$@"; }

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
  nohup "$UV" run "${OFF[@]}" python scripts/monitor_experiment.py "$OUT" --every 900 --recheck 3 >> "$W/monitor_experiment.log" 2>&1 &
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
    if [ "$MODE" = offline ]; then
      [ -d "$BUNDLE" ] || die "BUNDLE=$BUNDLE not found (set it in office/config.env, or leave it empty to set up online)"
      bash scripts/offline_bundle.sh load "$BUNDLE" || die "loading the bundle failed"
    else
      log "online setup (BUNDLE is empty)"
      if [ ! -x "$UV" ]; then
        log "installing uv (pip --user)"; python3 -m pip install -q --user uv || die "could not install uv"
        UV=$(command -v uv || echo "$HOME/.local/bin/uv")
      fi
      "$UV" sync --frozen -q || die "uv sync failed (Python packages)"
      if [ "$ENGINE" = llamacpp ] && [ -z "${LLAMA_BIN:-}" ]; then
        log "building llama-server with CUDA for this machine (~20-40 min, once) -> runs/llama"
        CUDA_ARCHS=${CUDA_ARCHS:-75} bash scripts/build_llamacpp.sh runs/llama || die "llama.cpp build failed"
        export LLAMA_BIN=$ROOT/runs/llama/llama-server
      fi
      if [ "$ENGINE" = llamacpp ] && [ ! -x runs/convert-venv/bin/python ]; then
        local req; req=$(dirname "$LLAMA_BIN")/convert/requirements/requirements-convert_hf_to_gguf.txt
        if [ -f "$req" ]; then
          log "Python environment for the GGUF converter -> runs/convert-venv"
          "$UV" venv -q --python 3.12 runs/convert-venv && "$UV" pip install -q --python runs/convert-venv -r "$req" pyyaml tqdm \
            || die "converter environment failed"
        fi
      fi
    fi
    [ -x .venv/bin/python ] || die "no .venv after setup"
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
  # task images (online mode; the bundle loads them offline)
  if [ "$MODE" = online ] && ! done_step images; then
    log "pulling task images that are not loaded yet (~5 GB each with shared layers; once)"
    PY scripts/pull_task_images.py --tasks "$GOLD_TASKS" --workers 4 || die "some task images could not be pulled"
    mark images
  fi
  # 4 gold
  if ! done_step gold; then
    log "gold-patch check on this machine..."
    PY scripts/check_gold_offline.py "$GOLD_OUT" --tasks "$GOLD_TASKS" --workers "$GOLD_WORKERS" || die "gold check failed"
    [ -s "$GOLD_OUT/tasks_ok.txt" ] || die "no task passed the gold check"
    log "tasks passing: $(wc -l < "$GOLD_OUT/tasks_ok.txt")"
    mark gold
  fi
  local common=("${OFF[@]}" --api-base "$(bases)" --workers "$WORKERS" --jobs-per-task "$JOBS_PER_TASK")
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

check_all() {  # read-only report of what is ready and what is missing
  ok() { printf "  %-8s %-14s %s\n" "$1" "$2" "$3"; }
  echo "mode: $MODE$([ "$MODE" = offline ] && echo " (BUNDLE=$BUNDLE)" || echo " (BUNDLE empty: set up from the internet)")"
  [ "$MODE" = offline ] && { [ -d "$BUNDLE" ] && ok OK bundle "$BUNDLE" || ok MISSING bundle "$BUNDLE not found"; }
  local g; g=$(nvidia-smi --query-gpu=index,name,memory.total --format=csv,noheader 2>/dev/null)
  [ -n "$g" ] && ok OK gpus "$(echo "$g" | wc -l) GPU(s): $(echo "$g" | cut -d, -f2 | sort | uniq -c | tr -s ' ' | tr '\n' ';')" || ok MISSING gpus "nvidia-smi gives nothing"
  if ! command -v docker > /dev/null; then ok MISSING docker "no docker command: task containers cannot run (see office/README.md)"
  elif ! docker info > /dev/null 2>&1; then ok MISSING docker "docker installed but not usable by $(whoami): $(docker info 2>&1 | grep -m1 -iE 'error|denied|cannot' | cut -c1-90)"
  else
    local root; root=$(docker info -f '{{.DockerRootDir}}')
    ok OK docker "$(docker info -f '{{.ServerVersion}}'), images in $root"
    ok INFO disk "$(df -BG --output=avail "$root" 2>/dev/null | tail -1 | tr -d ' ') free under $root (all 110 task images need ~150-250 GB)"
  fi
  ok INFO disk "$(df -BG --output=avail "$ROOT" | tail -1 | tr -d ' ') free under $ROOT (GGUF ~13 GB, build ~5 GB)"
  local md="" c; for c in "$MODEL_DIR" "$ROOT/$MODEL_DIR" "$ROOT/../$MODEL_DIR" "$HOME/$MODEL_DIR"; do [ -d "$c" ] && { md=$(cd "$c" && pwd); break; }; done
  if [ -z "$md" ]; then ok MISSING weights "MODEL_DIR=$MODEL_DIR not found (looked here, in the repo, next to it, in \$HOME)"
  else
    local gg st; gg=$(find "$md" -maxdepth 4 -name "*.gguf" -size +5G 2>/dev/null | head -1); st=$(find "$md" -maxdepth 4 -name "*.safetensors" ! -path "*/original/*" 2>/dev/null | wc -l)
    if [ -n "$gg" ]; then ok OK weights "$gg (GGUF, used directly)"
    elif [ "$st" -gt 0 ]; then ok OK weights "$md ($st safetensors file(s), $(du -sh "$md" | cut -f1); converted to GGUF once on first start)"
    else ok MISSING weights "$md has no .gguf or .safetensors"; fi
  fi
  if [ "$ENGINE" = llamacpp ]; then
    if [ -n "${LLAMA_BIN:-}" ]; then ok OK llama-server "$LLAMA_BIN"
    else
      local how="conda-forge CUDA toolkit (no conda found: Miniforge will be installed)"
      command -v mamba > /dev/null || command -v conda > /dev/null && how="conda-forge CUDA toolkit via $(command -v mamba || command -v conda)"
      docker info > /dev/null 2>&1 && how="Docker (nvidia/cuda image)"
      ok TODO llama-server "built on first start with $how, ~20-40 min"
    fi
  fi
  [ -x .venv/bin/python ] && ok OK python ".venv ready" || ok TODO python ".venv created on first start ($([ -x "$UV" ] && echo "uv $("$UV" --version | cut -d' ' -f2)" || echo "uv installed with pip"))"
  if [ "$MODE" = online ]; then
    local u code; for u in https://github.com https://pypi.org https://registry-1.docker.io/v2/ https://conda.anaconda.org https://huggingface.co; do
      code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "$u"); [ "$code" = 000 ] && ok BLOCKED internet "$u" || ok OK internet "$u ($code)"
    done
  fi
  echo "steps done: $(ls "$ST" 2>/dev/null | sed 's/.done//' | tr '\n' ' ')"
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
  check) check_all ;;
  logs) tail -n 50 -f "$LOG" ;;
  stop) stop_run ;;
  stop-all) stop_run; bash scripts/serve_replicas.sh stop ;;
  *) echo "usage: bash office/start.sh [start|check|status|logs|stop|stop-all]"; exit 1 ;;
esac
