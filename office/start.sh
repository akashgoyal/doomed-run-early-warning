#!/usr/bin/env bash
# One command for the whole GPU experiment on the office machine. Settings: office/config.env.
#
#   bash office/start.sh            # start, or resume after a crash / reboot / stop (same command)
#   bash office/start.sh status     # progress, servers, monitor alerts
#   bash office/start.sh stop       # graceful: running jobs finish and are saved; servers keep running
#   bash office/start.sh stop-all   # also stop the model servers
#   bash office/start.sh logs       # follow the log
#   bash office/start.sh check      # what is ready and what is missing (changes nothing)
#   bash office/start.sh selftest   # run one task image in the sandbox (Docker or udocker) now
#   bash office/start.sh images     # does the registry (IMAGE_MIRROR or Docker Hub) have all task images?
#   bash office/start.sh start exp1b    # a campaign: same steps with office/campaigns/exp1b.env on top
#   bash office/start.sh status exp1b   # (other model, folders and arms; docs/novelty_plan.md)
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
# campaign: second argument (e.g. `start exp1b`), or CAMPAIGN in the environment (the background re-run)
case "${2:-}" in ""|--foreground) ;; *) CAMPAIGN=$2 ;; esac
CAMPAIGN=${CAMPAIGN:-}
# status / stop / logs without a name act on the campaign that is running
if [ -z "$CAMPAIGN" ] && [ -z "${2:-}" ] && [ "${1:-start}" != start ]; then
  _p=$(cat "$ROOT/runs/office/start.pid" 2>/dev/null)
  [ -n "$_p" ] && kill -0 "$_p" 2>/dev/null && CAMPAIGN=$(cat "$ROOT/runs/office/start.campaign" 2>/dev/null)
fi
if [ -n "$CAMPAIGN" ]; then
  [ -f "$HERE/campaigns/$CAMPAIGN.env" ] || { echo "no campaign office/campaigns/$CAMPAIGN.env"; exit 1; }
  # shellcheck disable=SC1090
  source "$HERE/campaigns/$CAMPAIGN.env"
fi
export CAMPAIGN
SRV=${SRV_DIR:-runs/servers}; RESULTS=${RESULTS:-results/exp1}; RUN_MODEL=${RUN_MODEL:-hosted_vllm/openai/gpt-oss-20b}
ARMS=${ARMS:-control,intervene}; NARMS=$(echo "$ARMS" | tr , '\n' | grep -c .); SKIP_PILOT=${SKIP_PILOT:-0}
# weights: MODEL_DIR, else the first folder next to the repository matching MODEL_GLOB (campaigns)
if [ -n "${MODEL_GLOB:-}" ] && [ ! -d "$MODEL_DIR" ] && [ ! -d "$ROOT/$MODEL_DIR" ]; then
  for _g in $MODEL_GLOB; do  # patterns in order of preference
    for c in "$ROOT"/../basemodels/$_g "$ROOT"/../$_g; do [ -d "$c" ] && { MODEL_DIR=$c; break 2; }; done
  done
fi
for v in GGUF_OUT SERVED_NAME BASE_PORT CONVERT_OUTTYPE MAX_LEN; do [ -n "${!v:-}" ] && export "${v?}"; done
W=runs/office; ST=$W/state; CST=$ST${CAMPAIGN:+/$CAMPAIGN}; LOG=$W/start.log; mkdir -p "$ST" "$CST"
# Two modes: BUNDLE set = offline (everything from the bundle, never downloads);
# BUNDLE empty = online (Python packages, task images and llama-server are fetched or built here).
export LITELLM_LOCAL_MODEL_COST_MAP=True
if [ -n "${BUNDLE:-}" ]; then
  MODE=offline; OFF=(--offline); export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 UV_OFFLINE=1
else
  MODE=online; OFF=()
fi
export ENGINE MODEL_DIR GPU_GROUPS LLAMA_PARALLEL LLAMA_EXTRA
# Task sandbox: Docker if usable, else udocker (no daemon, no root; runs the same images through PRoot)
SANDBOX=${SANDBOX:-auto}
if [ "$SANDBOX" = auto ]; then if docker info > /dev/null 2>&1; then SANDBOX=docker; else SANDBOX=udocker; fi; fi
export DRW_SANDBOX=$SANDBOX
UDOCKER_DIR=${UDOCKER_DIR:-runs/udocker}; case "$UDOCKER_DIR" in /*) ;; *) UDOCKER_DIR=$ROOT/$UDOCKER_DIR ;; esac
export UDOCKER_DIR UDOCKER_DEFAULT_EXECUTION_MODE=${UDOCKER_EXECMODE:-P1}
# a registry that proxies Docker Hub, when Docker Hub itself is blocked (e.g. mirror.gcr.io)
[ -n "${IMAGE_MIRROR:-}" ] && export DRW_IMAGE_MIRROR=$IMAGE_MIRROR
# logins and URLs with tokens: office/secrets.env (not in git; template office/secrets.env.example)
if [ -f "$ROOT/office/secrets.env" ]; then set -a; . "$ROOT/office/secrets.env"; set +a; fi
# company mirrors from office/config.env (only the ones filled in are exported)
[ -n "${PIP_INDEX_URL:-}" ] && export PIP_INDEX_URL && export UV_DEFAULT_INDEX=${UV_DEFAULT_INDEX:-$PIP_INDEX_URL}
[ -n "${UV_DEFAULT_INDEX:-}" ] && export UV_DEFAULT_INDEX
[ -n "${CONDA_CHANNEL:-}" ] && export CONDA_CHANNEL
[ -n "${DRW_REGISTRY_HOST:-}" ] && export DRW_REGISTRY_HOST
if [ -n "${CA_BUNDLE:-}" ]; then
  export SSL_CERT_FILE=$CA_BUNDLE REQUESTS_CA_BUNDLE=$CA_BUNDLE CURL_CA_BUNDLE=$CA_BUNDLE PIP_CERT=$CA_BUNDLE \
    CONDA_SSL_VERIFY=$CA_BUNDLE GIT_SSL_CAINFO=$CA_BUNDLE UV_NATIVE_TLS=1
fi
export PATH="$ROOT/.venv/bin:$PATH"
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
# .venv with the pinned packages. uv.lock names pypi.org, so with a company index the pinned list
# (same versions and hashes) is exported and installed from that index instead.
make_venv() {
  if [ -z "${UV_DEFAULT_INDEX:-}" ]; then "$UV" sync --frozen -q; return; fi
  local req=runs/office/requirements.lock.txt
  mkdir -p runs/office
  "$UV" export --frozen -q --format requirements-txt --no-emit-project -o "$req" > /dev/null &&
    "$UV" venv -q --allow-existing .venv &&
    "$UV" pip install -q --python .venv -r "$req" &&
    "$UV" pip install -q --python .venv --no-deps -e .
}

log() { echo "$(date '+%F %T') $*"; }
done_step() { [ -f "$ST/$1.done" ]; }
mark() { date '+%F %T' > "$ST/$1.done"; log "step $1 done"; }
# pilot, main, analysis and sens belong to the campaign (setup, sandbox, images, gold are shared)
done_c() { [ -f "$CST/$1.done" ]; }
mark_c() { date '+%F %T' > "$CST/$1.done"; log "step $1${CAMPAIGN:+ ($CAMPAIGN)} done"; }
die() {
  if [ -f "$W/stop_requested" ]; then rm -f "$W/stop_requested"; log "stopped on request ($*). Resume: bash office/start.sh"; exit 1; fi
  log "STOPPED: $*"; log "fix it, then run: bash office/start.sh   (finished steps are kept)"; exit 1
}
servers_up() {
  local b; [ -f "$SRV/api_bases.txt" ] || return 1
  for b in $(tr , ' ' < "$SRV/api_bases.txt"); do curl -sf -m 5 "${b%/v1}/health" > /dev/null || return 1; done
}
bases() { if [ -n "${API_BASES:-}" ]; then echo "$API_BASES"; else cat "$SRV/api_bases.txt"; fi; }
other_servers_stop() {  # one model on the GPUs at a time: stop servers of other campaigns and of N3
  local d; for d in runs/servers runs/servers_* "${N3_DIR:-runs/n3}/servers"; do
    [ "$d" != "$SRV" ] && [ -s "$d/pids" ] && { log "stopping servers in $d (GPUs needed for $SRV)"; DIR=$d bash scripts/serve_replicas.sh stop > /dev/null 2>&1 || true; }
  done; true
}
runner_pid() { cat "$1/.runner.lock" 2>/dev/null; }

monitors_start() {
  monitors_stop
  nohup "$UV" run "${OFF[@]}" python scripts/monitor_experiment.py "$OUT" --every 900 --recheck 3 --stuck-min "${STUCK_MIN:-120}" >> "$W/monitor_experiment.log" 2>&1 &
  echo $! > "$W/monitor_experiment.pid"
  local gm=(--run "$OUT" --every 300 --servers-dir "$SRV"); [ -n "${API_BASES:-}" ] && gm+=(--api-base "$API_BASES") || { [ "${MONITOR_RESTART:-1}" = 1 ] && gm+=(--restart-dead); }
  nohup python3 scripts/monitor_gpus.py "${gm[@]}" >> "$W/monitor_gpus.log" 2>&1 &
  echo $! > "$W/monitor_gpus.pid"
  log "monitors running: $W/monitor_experiment.log, $W/monitor_gpus.log"
}
monitors_stop() { local f; for f in "$W"/monitor_*.pid; do [ -f "$f" ] && kill "$(cat "$f")" 2>/dev/null; rm -f "$f"; done; }

run_steps() {
  rm -f "$W/stop_requested"; log "=== start (config $CONFIG${CAMPAIGN:+, campaign $CAMPAIGN: model $RUN_MODEL, arms $ARMS, out $OUT}) ==="
  [ -d "$MODEL_DIR" ] || [ -d "$ROOT/$MODEL_DIR" ] || [ -d "$ROOT/../$MODEL_DIR" ] || [ -n "${API_BASES:-}" ] || [ -n "${GGUF:-}" ] \
    || die "weights not found: MODEL_DIR=$MODEL_DIR${MODEL_GLOB:+ (or ../basemodels/$MODEL_GLOB)}. Folders next to the repo: $(ls "$ROOT/../basemodels" 2>/dev/null | tr '\n' ' ')"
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
      make_venv || die "installing Python packages failed${UV_DEFAULT_INDEX:+ (index $UV_DEFAULT_INDEX)}"
      if [ "$ENGINE" = llamacpp ] && [ -z "${LLAMA_BIN:-}" ] && [ -z "${API_BASES:-}" ]; then
        pre=${LLAMA_PREBUILT:-}; pre=${pre#github:}
        if [ -n "$pre" ] && bash scripts/fetch_llama_prebuilt.sh "${pre%/*}" "${pre##*/}" runs/llama; then
          log "using the prebuilt llama-server ($pre)"
        else
          log "building llama-server with CUDA for this machine (~30-90 min, once) -> runs/llama"
          CUDA_ARCHS=${CUDA_ARCHS:-75} bash scripts/build_llamacpp.sh runs/llama || die "llama.cpp build failed"
        fi
        export LLAMA_BIN=$ROOT/runs/llama/llama-server
      fi
      if [ "$ENGINE" = llamacpp ] && [ -n "${LLAMA_BIN:-}" ] && [ ! -x runs/convert-venv/bin/python ]; then
        local req; req=$(dirname "$LLAMA_BIN")/convert/requirements/requirements-convert_hf_to_gguf.txt
        if [ -f "$req" ]; then
          log "Python environment for the GGUF converter -> runs/convert-venv"
          "$UV" venv -q --python 3.12 runs/convert-venv && "$UV" pip install -q --python runs/convert-venv -r "$req" pyyaml tqdm \
            || die "converter environment failed"
        fi
      fi
    fi
    [ -x .venv/bin/python ] || die "no .venv after setup"
    if [ "$SANDBOX" = udocker ]; then
      [ "$(id -u)" != 0 ] || die "udocker refuses to run as root: start as a normal user"
      if [ ! -x .venv/bin/udocker ]; then
        [ "$MODE" = online ] || die "udocker is not in .venv and BUNDLE mode cannot download it"
        log "installing udocker (tasks run without Docker) -> .venv, tools in $UDOCKER_DIR"
        "$UV" pip install -q --python .venv udocker || die "could not install udocker"
      fi
      mkdir -p "$UDOCKER_DIR"; udocker install > /dev/null 2>&1 || die "udocker install (PRoot tools) failed"
    fi
    mark setup
  fi
  # 2 checks (every start)
  if [ -z "${API_BASES:-}" ]; then
    nvidia-smi --query-gpu=index,name,memory.total,memory.used --format=csv,noheader || die "nvidia-smi failed: no GPU driver?"
  fi
  local root free
  if [ "$SANDBOX" = docker ]; then
    docker info > /dev/null 2>&1 || die "Docker is not running or not usable by this user"
    root=$(docker info -f '{{.DockerRootDir}}')
  else
    command -v udocker > /dev/null || die "udocker not found (setup step installs it; delete $ST/setup.done to redo)"
    root=$UDOCKER_DIR
  fi
  free=$(df -BG --output=avail "$root" | tail -1 | tr -dc 0-9)
  log "sandbox $SANDBOX; images and sandboxes in $root: ${free} GB free"
  [ "$free" -ge "${MIN_FREE_GB:-30}" ] || die "under ${MIN_FREE_GB:-30} GB free under $root"
  # sandbox self-test once: a real task image must start and run commands
  if ! done_step sandbox; then
    local img; img=$(selftest_image)
    log "sandbox self-test with $img (pulls it if needed)..."
    PY -m drw.sandbox "$img" | tee "$W/sandbox_selftest.json"
    grep -q '"ok": true' "$W/sandbox_selftest.json" || die "the $SANDBOX sandbox could not run a task image; see $W/sandbox_selftest.json (udocker: try UDOCKER_EXECMODE=P2 in office/config.env)"
    mark sandbox
  fi
  # 3 servers (every start: reuse if healthy)
  if [ -n "${API_BASES:-}" ]; then
    log "using servers from API_BASES: $API_BASES"
  elif servers_up; then
    log "servers already up: $(cat "$SRV/api_bases.txt")"
  else
    if [ -n "${GGUF_OUT:-}" ] && [ ! -s "$GGUF_OUT" ] && [ -d "$MODEL_DIR" ]; then  # conversion needs about the weights' size
      local need have; need=$(find "$MODEL_DIR" -maxdepth 4 -name "*.safetensors" ! -path "*/original/*" -print0 | du -cBG --files0-from=- 2>/dev/null | tail -1 | cut -f1 | tr -dc 0-9); mkdir -p "$(dirname "$GGUF_OUT")"
      have=$(df -BG --output=avail "$(dirname "$GGUF_OUT")" | tail -1 | tr -dc 0-9)
      [ "${have:-0}" -gt "$(( ${need:-0} + 10 ))" ] || die "converting $MODEL_DIR needs ~${need} GB under $(dirname "$GGUF_OUT"); ${have} GB free"
    fi
    other_servers_stop; sleep 5
    log "starting servers on GPU groups: $GPU_GROUPS from $MODEL_DIR -> $SRV (first start converts the weights to GGUF, ~5-60 min)"
    DIR=$SRV bash scripts/serve_replicas.sh start "$GPU_GROUPS" || die "a server failed its check; see $SRV/server_*.log"
  fi
  # task images (online mode; the bundle loads them offline)
  if [ "$MODE" = online ] && ! done_step images; then
    log "pulling task images that are not loaded yet (~5 GB each with shared layers; once)"
    PY scripts/pull_task_images.py --tasks "$GOLD_TASKS" --workers 4 || die "some task images could not be pulled"
    mark images
  fi
  # E3 campaigns (KIND=e3): branch recorded control runs; no gold check, pilot or arms
  if [ "${KIND:-}" = e3 ]; then e3_steps; return; fi
  # 4 gold
  if ! done_step gold; then
    log "gold-patch check on this machine..."
    PY scripts/check_gold_offline.py "$GOLD_OUT" --tasks "$GOLD_TASKS" --workers "$GOLD_WORKERS" || die "gold check failed"
    [ -s "$GOLD_OUT/tasks_ok.txt" ] || die "no task passed the gold check"
    log "tasks passing: $(wc -l < "$GOLD_OUT/tasks_ok.txt")"
    mark gold
  fi
  local common=("${OFF[@]}" --api-base "$(bases)" --workers "$WORKERS" --jobs-per-task "$JOBS_PER_TASK" --model "$RUN_MODEL" --arms "$ARMS")
  # 5 pilot
  [ "$SKIP_PILOT" = 1 ] && ! done_c pilot && { log "pilot skipped for this campaign"; mark_c pilot; }
  if ! done_c pilot; then
    log "pilot: $PILOT_TASKS, $PILOT_LIMIT tasks x $PILOT_RUNS runs x arms $ARMS -> $PILOT_OUT"
    date +%s > "$CST/pilot_since"  # run-time projection: jobs finished under the current settings
    PY scripts/run_experiment.py --out "$PILOT_OUT" --tasks "$PILOT_TASKS" --limit-tasks "$PILOT_LIMIT" \
       --runs "$PILOT_RUNS" "${common[@]}" || die "pilot runner exited with an error"
    local n; n=$(PY -c "import sys;sys.path.insert(0,'scripts');from run_experiment import read_done;from pathlib import Path;print(len(read_done(Path('$PILOT_OUT/results.jsonl'))))" 2>/dev/null | tail -1)
    local want=$((PILOT_LIMIT * PILOT_RUNS * NARMS))
    [ "${n:-0}" -ge "$want" ] || die "pilot has $n of $want jobs (stopped early); rerun to continue"
    local rate; rate=$(python3 -c "
import json
r=[json.loads(l) for l in open('$PILOT_OUT/results.jsonl') if l.strip()]
c=[x for x in r if x.get('arm')=='control']
print(sum(bool(x.get('resolved')) for x in c)/max(len(c),1))" 2>/dev/null || echo 0)
    local fmt; fmt=$(python3 -c "
import json
c=[json.loads(l) for l in open('$PILOT_OUT/results.jsonl') if l.strip()]; c=[x for x in c if x.get('arm')=='control']
print(sum(x.get('exit_status')=='RepeatedFormatError' for x in c)/max(len(c),1))" 2>/dev/null || echo 1)
    log "pilot control resolve rate: $rate (threshold $PILOT_MIN_RESOLVE); repeated-format exits: $fmt (limit ${PILOT_MAX_FORMAT_EXIT:-1})" | tee "$CST/pilot_gate.txt"
    if python3 -c "import sys;sys.exit(0 if $rate < $PILOT_MIN_RESOLVE or $fmt > ${PILOT_MAX_FORMAT_EXIT:-1} else 1)"; then
      die "pilot gate not met for $RUN_MODEL (docs/novelty_plan.md, docs/methods_plan.md): record it and report; the main run of this campaign is not started"
    fi
    # outcome-blind run-time rule (docs/novelty_plan.md): fewer attempts if the main run would take too long
    if [ -n "${MAX_MAIN_DAYS:-}" ]; then
      local ntask; ntask=$(wc -l < "$GOLD_OUT/tasks_ok.txt")
      MAIN_RUNS=$(python3 -c "
import json
r=[json.loads(l) for l in open('$PILOT_OUT/results.jsonl') if l.strip()]
since=float(open('$CST/pilot_since').read()) if __import__('os').path.exists('$CST/pilot_since') else 0
new=[x for x in r if x.get('finished_at',0)>=since]; r=new if len(new)>=8 else r
per=sum(x.get('wall_s',0) for x in r)/max(len(r),1); days=$ntask*$MAIN_RUNS*$NARMS*per/($WORKERS*$JOBS_PER_TASK)/86400
print($MAIN_RUNS if days <= $MAX_MAIN_DAYS else ${MAIN_RUNS_REDUCED:-3})" 2>/dev/null || echo "$MAIN_RUNS")
      log "projected from pilot wall time: MAIN_RUNS=$MAIN_RUNS (limit $MAX_MAIN_DAYS days)"
    fi
    echo "$MAIN_RUNS" > "$CST/main_runs"
    mark_c pilot
  fi
  # 6 main
  [ -s "$CST/main_runs" ] && MAIN_RUNS=$(cat "$CST/main_runs")
  if ! done_c main; then
    monitors_start
    log "confirmatory run: tasks from $GOLD_OUT/tasks_ok.txt x $MAIN_RUNS runs x arms $ARMS -> $OUT"
    # tasks part-done under the old parse-error rule rerun whole under the new one (docs/decisions.md 2026-12-21)
    [ -f "$OUT/run_config.json" ] && PY scripts/requeue_mixed_tasks.py --out "$OUT" --apply
    PY scripts/run_experiment.py --out "$OUT" --tasks "@$GOLD_OUT/tasks_ok.txt" --runs "$MAIN_RUNS" "${common[@]}"
    local rc=$?
    local n want; n=$(PY -c "import sys;sys.path.insert(0,'scripts');from run_experiment import read_done;from pathlib import Path;print(len(read_done(Path('$OUT/results.jsonl'))))" 2>/dev/null | tail -1)
    want=$(( $(wc -l < "$GOLD_OUT/tasks_ok.txt") * MAIN_RUNS * NARMS ))
    monitors_stop
    [ "$rc" = 0 ] && [ "${n:-0}" -ge "$want" ] || die "main run has $n of $want jobs (runner exit $rc); rerun to continue"
    mark_c main
  fi
  # 7 analysis
  if ! done_c analysis; then
    if [ "$NARMS" = 2 ]; then PY scripts/analyze_experiment.py "$OUT" "$RESULTS" || die "analysis failed"
    else log "one arm: no arm comparison (analysed with the other agents, docs/novelty_plan.md E4)"; fi
    mark_c analysis
  fi
  # 8 pre-specified sensitivity rerun (docs/decisions.md 2026-12-21/22): every task recorded under the
  # old parse-error rule, all runs and both arms, again under the new rule, into a separate folder
  if [ "${SENS_RUN:-1}" = 1 ] && ! done_c sens; then
    mkdir -p "$SENS_OUT"
    python3 -c "import json;r=[json.loads(l) for l in open('$OUT/results.jsonl') if l.strip()];print('\n'.join(sorted({x['task'] for x in r if 'parse_policy' not in x})))" > "$SENS_OUT/tasks.txt"
    if [ -s "$SENS_OUT/tasks.txt" ]; then
      monitors_start
      log "sensitivity rerun: $(wc -l < "$SENS_OUT/tasks.txt") old-rule tasks x $MAIN_RUNS runs x 2 arms -> $SENS_OUT"
      PY scripts/run_experiment.py --out "$SENS_OUT" --tasks "@$SENS_OUT/tasks.txt" --runs "$MAIN_RUNS" "${common[@]}"
      local rc2=$? n2 want2; monitors_stop
      n2=$(grep -c . "$SENS_OUT/results.jsonl" 2>/dev/null); want2=$(( $(wc -l < "$SENS_OUT/tasks.txt") * MAIN_RUNS * 2 ))
      [ "$rc2" = 0 ] && [ "${n2:-0}" -ge "$want2" ] || die "sensitivity run has $n2 of $want2 jobs (runner exit $rc2); rerun to continue"
      PY scripts/analyze_sensitivity.py "$OUT" "$SENS_OUT" results/exp1_sens || die "sensitivity analysis failed"
    fi
    mark_c sens
  fi
  if [ "$NARMS" = 2 ]; then log "=== all steps done${CAMPAIGN:+ ($CAMPAIGN)}. Results: $OUT/results.jsonl; summary: $RESULTS/summary.md ==="
  else log "=== all steps done${CAMPAIGN:+ ($CAMPAIGN)}. Results: $OUT/results.jsonl (one arm: compare cells with scripts/analyze_e4.py, docs/OFFICE_HANDOFF.md) ==="; fi
}

e3_steps() {  # docs/novelty_plan.md E3: plan -> branches -> analysis
  if [ ! -s "$SOURCE/results.jsonl" ] && [ -s "$OUT/source_trajs.tar.gz" ]; then  # copied from another pod
    log "unpacking $OUT/source_trajs.tar.gz -> $SOURCE"
    mkdir -p "$SOURCE" && python3 -c "import tarfile,sys;tarfile.open(sys.argv[1]).extractall(sys.argv[2],filter='data')" "$OUT/source_trajs.tar.gz" "$SOURCE" || die "unpack failed"
  fi
  [ -s "$SOURCE/results.jsonl" ] || die "no source runs in $SOURCE (E3 branches the control runs recorded there)"
  if ! done_c plan; then
    log "E3 plan from $SOURCE -> $OUT (budget 1600, max ${MAX_DAYS:-0} days at $((WORKERS * JOBS_PER_TASK)) jobs at a time)"
    PY scripts/e3_plan.py "$SOURCE" "$OUT" --max-days "${MAX_DAYS:-0}" --concurrency "$((WORKERS * JOBS_PER_TASK))" | grep -v UV_ | tee -a "$LOG" || die "E3 plan failed"
    mark_c plan
  fi
  if ! done_c main; then
    log "E3 branches: $(grep -c . "$OUT/plan.jsonl") jobs, $RUN_MODEL on $(bases)"
    PY scripts/run_branches.py --out "$OUT" --source "$SOURCE" --model "$RUN_MODEL" --api-base "$(bases)" \
       --workers "$WORKERS" --jobs-per-task "$JOBS_PER_TASK" "${OFF[@]}"
    local rc=$? n want; n=$(grep -c . "$OUT/results.jsonl" 2>/dev/null); want=$(grep -c . "$OUT/plan.jsonl")
    [ "$rc" = 0 ] && [ "${n:-0}" -ge "$want" ] || die "E3 has $n of $want branch jobs (runner exit $rc); rerun to continue"
    mark_c main
  fi
  if ! done_c replay_check; then  # post-hoc diagnostics: full mismatch lists for prefixes left unknown (no model calls)
    PY scripts/e3_replay_check.py "$OUT" --workers "$WORKERS" "${OFF[@]}" | grep -v UV_ || die "E3 replay check failed"
    mark_c replay_check
  fi
  if ! done_c analysis; then
    PY scripts/analyze_e3.py "$OUT" "$RESULTS" | grep -v UV_ || die "E3 analysis failed"
    mark_c analysis
  fi
  log "=== E3 ($CAMPAIGN) done: $RESULTS/summary.md ==="
}

e3_status() {
  local n want f; want=$(grep -c . "$OUT/plan.jsonl" 2>/dev/null || echo 0); n=$(grep -c . "$OUT/results.jsonl" 2>/dev/null || echo 0)
  echo "$OUT: $n of $want branch jobs; last: $(tail -1 "$OUT/runner.log" 2>/dev/null)"
  [ -s "$OUT/plan_meta.json" ] && python3 -c "import json;m=json.load(open('$OUT/plan_meta.json'));print('plan:', {k: m[k] for k in ('mixed_groups','groups_planned','jobs','projected_days','jobs_by_k')})"
  [ -s "$OUT/results.jsonl" ] && python3 - "$OUT/results.jsonl" <<'PYEOF'
import json, sys, time
r = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
now = time.time(); last = [x for x in r if now - x.get("finished_at", 0) < 3600]
print(f"faithful replays {sum(x['faithful'] for x in r)}/{len(r)}; runner errors {sum(x['exit_status'] == 'Error' for x in r)}; "
      f"last hour {len(last)} jobs; mean {sum(x['wall_s'] for x in r) / len(r) / 60:.0f} min per job")
PYEOF
  ls "$OUT/running" 2>/dev/null | wc -l | sed 's/^/jobs in progress: /'
}

status() {
  if [ "${KIND:-}" = e3 ]; then
    echo "campaign $CAMPAIGN (E3): steps done $(ls "$CST" 2>/dev/null | grep '\.done$' | sed 's/.done//' | tr '\n' ' ')"
    local p; p=$(cat "$W/start.pid" 2>/dev/null); if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then echo "start.sh running (pid $p)"; else echo "start.sh not running"; fi
    e3_status
    [ -s "$SRV/pids" ] && python3 scripts/monitor_gpus.py --servers-dir "$SRV" 2>/dev/null | tail -25
    echo "--- last lines of $LOG"; tail -n 6 "$LOG" 2>/dev/null
    return
  fi
  echo "steps done: $(ls "$ST" 2>/dev/null | grep '\.done$' | sed 's/.done//' | tr '\n' ' ')${CAMPAIGN:+; campaign $CAMPAIGN: $(ls "$CST" 2>/dev/null | grep '\.done$' | sed 's/.done//' | tr '\n' ' ')}"
  [ -n "$CAMPAIGN" ] && [ -f "$CST/pilot_gate.txt" ] && cat "$CST/pilot_gate.txt"
  local p; p=$(cat "$W/start.pid" 2>/dev/null); if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then echo "start.sh running (pid $p)"; else echo "start.sh not running"; fi
  local dirs=("$PILOT_OUT" "$OUT"); [ "${SENS_RUN:-1}" = 1 ] && dirs+=("$SENS_OUT")
  for d in "${dirs[@]}"; do
    [ -f "$d/results.jsonl" ] && echo "$d: $(grep -c . "$d/results.jsonl") jobs recorded; last: $(tail -1 "$d/runner.log" 2>/dev/null)"
  done
  local act="$OUT"; [ -f "$OUT/run_config.json" ] || act="$PILOT_OUT"   # the run in progress: main, else pilot
  [ -f "$act/run_config.json" ] && PY scripts/monitor_experiment.py "$act" --stuck-min "${STUCK_MIN:-120}" 2>/dev/null | grep -v UV_
  if [ "$act" = "$PILOT_OUT" ] && [ -f "$PILOT_OUT/results.jsonl" ] && [ -s "$GOLD_OUT/tasks_ok.txt" ]; then
    python3 - "$PILOT_OUT/results.jsonl" "$CST/pilot_since" "$(wc -l < "$GOLD_OUT/tasks_ok.txt")" "$MAIN_RUNS" "$NARMS" "$((WORKERS * JOBS_PER_TASK))" "${MAX_MAIN_DAYS:-}" <<'PYEOF'
import json, sys
import os
r = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
since = float(open(sys.argv[2]).read()) if os.path.exists(sys.argv[2]) else 0
new = [x for x in r if x.get("finished_at", 0) >= since]
note = f" (the {len(new)} finished since the pilot (re)started)" if len(new) >= 8 else " (all; fewer than 8 since the last (re)start)"
r = new if len(new) >= 8 else r
nt, runs, arms, workers, lim = int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6]), sys.argv[7]
if r:
    per = sum(x.get("wall_s", 0) for x in r) / len(r)
    days = nt * runs * arms * per / workers / 86400
    print(f"pilot jobs used{note}: {len(r)}, mean {per/60:.0f} min per job -> main run ({nt} tasks x {runs} x {arms} arms, "
          f"{workers} jobs at a time) ~{days:.1f} days" + (f" (limit {lim} days; above it the main run uses fewer attempts)" if lim else ""))
PYEOF
  fi
  if [ -n "${API_BASES:-}" ] || [ -s "$SRV/pids" ]; then
    python3 scripts/monitor_gpus.py --servers-dir "$SRV" ${API_BASES:+--api-base "$API_BASES"} ${OUT:+--run "$OUT"} 2>/dev/null | tail -25
  else
    echo "servers ($SRV): not started yet (weights may still be converting; see the log lines below)"
    nvidia-smi --query-gpu=index,utilization.gpu,memory.used --format=csv,noheader 2>/dev/null
  fi
  echo "--- last lines of $LOG"; tail -n 6 "$LOG" 2>/dev/null
}

selftest_image() {  # image of the first task of GOLD_TASKS (a task list), else of the first experiment task
  PY -c "
import sys; sys.path.insert(0, 'scripts')
from run_experiment import load_tasks
t = load_tasks('data'); g = '$GOLD_TASKS'
tid = g.split(',')[0] if '__' in g else t.index[0]
print(t.loc[tid, 'docker_image'])" 2>/dev/null | tail -1
}

check_all() {  # read-only report of what is ready and what is missing
  ok() { printf "  %-8s %-14s %s\n" "$1" "$2" "$3"; }
  echo "mode: $MODE$([ "$MODE" = offline ] && echo " (BUNDLE=$BUNDLE)" || echo " (BUNDLE empty: set up from the internet)")"
  [ "$MODE" = offline ] && { [ -d "$BUNDLE" ] && ok OK bundle "$BUNDLE" || ok MISSING bundle "$BUNDLE not found"; }
  local g; g=$(nvidia-smi --query-gpu=index,name,memory.total --format=csv,noheader 2>/dev/null)
  [ -n "$g" ] && ok OK gpus "$(echo "$g" | wc -l) GPU(s): $(echo "$g" | cut -d, -f2 | sort | uniq -c | tr -s ' ' | tr '\n' ';')" || ok MISSING gpus "nvidia-smi gives nothing"
  if docker info > /dev/null 2>&1; then
    local droot; droot=$(docker info -f '{{.DockerRootDir}}')
    ok OK sandbox "Docker $(docker info -f '{{.ServerVersion}}'), images in $droot ($(df -BG --output=avail "$droot" | tail -1 | tr -d ' ') free)"
  else
    ok INFO docker "not usable here: tasks will run with udocker (no daemon, no root needed)"
    [ "$(id -u)" = 0 ] && ok MISSING user "running as root: udocker needs a normal user"
    if command -v udocker > /dev/null; then ok OK udocker "$(command -v udocker); data in $UDOCKER_DIR"
    else ok TODO udocker "installed on first start (pip) into .venv"; fi
    mkdir -p "$UDOCKER_DIR" 2>/dev/null
    ok INFO disk "$(df -BG --output=avail "$UDOCKER_DIR" 2>/dev/null | tail -1 | tr -d ' ') free under $UDOCKER_DIR (task images ~60-100 GB as layers, plus ~5 GB per running job)"
    local pt; pt=$(cat /proc/sys/kernel/yama/ptrace_scope 2>/dev/null || echo "?")
    ok INFO ptrace "yama ptrace_scope=$pt (PRoot needs ptrace of its own children; 0 or 1 is fine)"
    [ -f "$ST/sandbox.done" ] && ok OK selftest "passed ($(grep -o '"exec_s": [0-9.]*' "$W/sandbox_selftest.json" 2>/dev/null))" || ok TODO selftest "runs on first start: bash office/start.sh selftest to try now"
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
      docker info > /dev/null 2>&1 && how="Docker (nvidia/cuda image)"; true
      ok TODO llama-server "built on first start with $how, ~20-40 min"
    fi
  fi
  [ -x .venv/bin/python ] && ok OK python ".venv ready" || ok TODO python ".venv created on first start ($([ -x "$UV" ] && echo "uv $("$UV" --version | cut -d' ' -f2)" || echo "uv installed with pip"))"
  echo "network (the real requests a download makes):"
  python3 scripts/probe_registries.py "$(selftest_image)" 2>&1 | tail -n +2
  echo "steps done: $(ls "$ST" 2>/dev/null | sed 's/.done//' | tr '\n' ' ')"
}

kill_tree() {  # a process and all its descendants (children first listed, then signalled together)
  local p=$1 all=$1 kids
  while [ -n "$p" ]; do kids=$(pgrep -P "$(echo $p | tr ' ' ',')" | tr '\n' ' '); all="$all $kids"; p=$kids; done
  kill -TERM $all 2>/dev/null; sleep 3; kill -KILL $all 2>/dev/null; true
}

stop_run() {
  local d p; touch "$W/stop_requested"
  for d in "$OUT" "$PILOT_OUT" "$SENS_OUT"; do
    p=$(runner_pid "$d"); [ -n "$p" ] && kill -0 "$p" 2>/dev/null && { kill -TERM "$p"; log "asked runner $p ($d) to finish its running jobs and stop"; }
  done
  p=$(cat "$W/start.pid" 2>/dev/null)
  if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then
    local r1 r2 r3; r1=$(runner_pid "$OUT"); r2=$(runner_pid "$PILOT_OUT"); r3=$(runner_pid "$SENS_OUT")
    if { [ -n "$r1" ] && kill -0 "$r1" 2>/dev/null; } || { [ -n "$r2" ] && kill -0 "$r2" 2>/dev/null; } || { [ -n "$r3" ] && kill -0 "$r3" 2>/dev/null; }; then
      log "start.sh (pid $p) exits when the runner has stopped"
    else  # still in setup (e.g. compiling llama-server): end it and everything it started; a rerun resumes
      kill_tree "$p"
      log "stopped setup (pid $p and its processes); 'bash office/start.sh start' resumes it"
    fi
  fi
  monitors_stop
}

# N3 (docs/n3_stoploss_plan.md): re-score the published StopLoss monitor on our SWE-rebench runs.
# Downloads release n3-stoploss-v1, stops the gpt-oss servers, starts one StopLoss server per GPU,
# scores every window (resumable), checks the adapter on a sample, and writes results/n3/summary.md.
N3_DIR=${N3_DIR:-runs/n3}; N3_TAG=${N3_TAG:-n3-stoploss-v1}; N3_PORT=${N3_PORT:-8100}
N3_GPUS=${N3_GPUS:-$(nvidia-smi --query-gpu=index --format=csv,noheader 2>/dev/null | tr '\n' ' ')}
n3_up() { [ -f "$1/api_bases.txt" ] || return 1; local b; for b in $(tr , ' ' < "$1/api_bases.txt"); do curl -sf -m 5 "${b%/v1}/health" > /dev/null || return 1; done; }
n3_steps() {
  rm -f "$W/stop_requested"; log "=== N3 start ==="
  [ -x .venv/bin/python ] || make_venv || die "no .venv"
  local repo=${LLAMA_PREBUILT#github:}; repo=${repo%/*}
  log "downloading $repo release $N3_TAG -> $N3_DIR/model (~8.5 GB, once; resumes)"
  PYTHON="$ROOT/.venv/bin/python" bash scripts/n3_fetch.sh "$repo" "$N3_TAG" "$N3_DIR/model" || die "N3 download failed"
  local d="$N3_DIR/servers" bases
  if n3_up "$d"; then
    log "StopLoss servers already up"
  else
    log "stopping the gpt-oss servers and starting StopLoss servers on GPUs: $N3_GPUS"
    bash scripts/serve_replicas.sh stop > /dev/null 2>&1 || true
    SRV=$d other_servers_stop
    sleep 10
    ENGINE=llamacpp GGUF="$ROOT/$N3_DIR/model/base-q8_0.gguf" DIR="$d" BASE_PORT=$N3_PORT MAX_LEN=2048 LLAMA_PARALLEL=2 \
      SERVED_NAME=stoploss LLAMA_EXTRA="--lora $ROOT/$N3_DIR/model/stoploss-lora-f16.gguf" \
      bash scripts/serve_replicas.sh start "$N3_GPUS" 2>&1 | grep -E "^up:|NOT UP|exited" || true
  fi
  bases=$(sed 's|/v1||g' "$d/api_bases.txt")
  for b in $(tr , ' ' <<< "$bases"); do curl -sf -m 5 "$b/health" > /dev/null || die "StopLoss server $b is not up (see $d/server_*.log)"; done
  log "scoring windows on $(tr , ' ' <<< "$bases" | wc -w) server(s) -> $N3_DIR/scores.jsonl"
  PY scripts/n3_score.py --windows "$N3_DIR/model/windows.jsonl.gz" --meta "$N3_DIR/model/windows.meta.json" \
     --servers "$bases" --out "$N3_DIR/scores.jsonl" || die "scoring failed"
  log "adapter check: 500 windows with the LoRA off"
  PY scripts/n3_score.py --windows "$N3_DIR/model/windows.jsonl.gz" --meta "$N3_DIR/model/windows.meta.json" \
     --servers "$bases" --out "$N3_DIR/scores_lora_off.jsonl" --limit 500 --lora-scale 0 || die "adapter check failed"
  PY scripts/n3_eval.py "$N3_DIR/model/windows.jsonl.gz" "$N3_DIR/scores.jsonl" results/n3 \
     --base-scores "$N3_DIR/scores_lora_off.jsonl" || die "N3 evaluation failed"
  log "=== N3 done: results/n3/summary.md (StopLoss servers still up; 'DIR=$d bash scripts/serve_replicas.sh stop' frees the GPUs) ==="
}

case "${1:-start}" in
  start)
    p=$(cat "$W/start.pid" 2>/dev/null)
    if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then echo "already running (pid $p). bash office/start.sh status | logs | stop"; exit 0; fi
    p=$(cat "$W/n3.pid" 2>/dev/null)
    if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then echo "N3 is still running (pid $p): wait for it (bash office/start.sh n3-status)"; exit 1; fi
    if [ "${2:-}" = "--foreground" ]; then echo $$ > "$W/start.pid"; echo "$CAMPAIGN" > "$W/start.campaign"; run_steps 2>&1 | tee -a "$LOG"; exit "${PIPESTATUS[0]}"; fi
    CAMPAIGN=$CAMPAIGN setsid nohup bash "$0" start --foreground > /dev/null 2>&1 < /dev/null &  # own process group: `stop` can end setup
    sleep 3; p=$(cat "$W/start.pid" 2>/dev/null)
    if [ -z "$p" ] || ! kill -0 "$p" 2>/dev/null; then echo "stopped right away:"; tail -4 "$LOG"; exit 1; fi
    echo "started in the background (pid $p). Log: $LOG"
    echo "  bash office/start.sh logs     # follow    |  bash office/start.sh status   |  bash office/start.sh stop"
    [ -n "$CAMPAIGN" ] && echo "  campaign $CAMPAIGN: commands without a name act on it while it runs" ;;
  status) status ;;
  check) check_all ;;
  images) [ -x .venv/bin/python ] || { echo "creating .venv..."; make_venv || exit 1; }
    echo "which task images does ${DRW_IMAGE_MIRROR:-Docker Hub} serve? (list: office/task_images.txt)"
    PY scripts/pull_task_images.py --check ;;
  selftest)
    [ -x .venv/bin/python ] || { echo "creating .venv..."; make_venv || exit 1; }
    if [ "$SANDBOX" = udocker ] && [ ! -x .venv/bin/udocker ]; then
      echo "installing udocker..."; "$UV" pip install -q --python .venv udocker || exit 1
    fi
    [ "$SANDBOX" = udocker ] && { mkdir -p "$UDOCKER_DIR"; udocker install > /dev/null 2>&1 || { echo "udocker install failed"; exit 1; }; }
    img=${2:-$(selftest_image)}
    echo "sandbox $SANDBOX, image $img (pulls it if needed, ~5 GB)"; PY -m drw.sandbox "$img" ;;
  pull)  # download every task image now (start does this too, once); resumable
    [ -x .venv/bin/python ] || { echo "creating .venv..."; make_venv || exit 1; }
    if [ "$SANDBOX" = udocker ] && [ ! -x .venv/bin/udocker ]; then
      echo "installing udocker..."; "$UV" pip install -q --python .venv udocker || exit 1
    fi
    [ "$SANDBOX" = udocker ] && { mkdir -p "$UDOCKER_DIR"; udocker install > /dev/null 2>&1 || { echo "udocker install failed"; exit 1; }; }
    PY scripts/pull_task_images.py --tasks "$GOLD_TASKS" --workers 4 && mark images ;;
  logs) tail -n 50 -f "$LOG" ;;
  stop) stop_run ;;
  stop-all) stop_run; for d in runs/servers runs/servers_* "$N3_DIR/servers"; do [ -s "$d/pids" ] && DIR=$d bash scripts/serve_replicas.sh stop 2>/dev/null; done; true ;;
  n3)
    p=$(cat "$W/n3.pid" 2>/dev/null)
    if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then echo "N3 already running (pid $p). bash office/start.sh n3-status"; exit 0; fi
    p=$(cat "$W/start.pid" 2>/dev/null)
    if [ -n "$p" ] && kill -0 "$p" 2>/dev/null; then echo "the experiment (start.sh, pid $p) is still running: wait for it or stop it first"; exit 1; fi
    if [ "${2:-}" = "--foreground" ]; then echo $$ > "$W/n3.pid"; n3_steps 2>&1 | tee -a "$W/n3.log"; exit "${PIPESTATUS[0]}"; fi
    setsid nohup bash "$0" n3 --foreground > /dev/null 2>&1 < /dev/null &
    sleep 3; echo "N3 started in the background. Log: $W/n3.log   Progress: bash office/start.sh n3-status" ;;
  n3-control)  # diagnostic after N3: score a sample of StopLoss's own training windows (scripts/n3_control.py)
    n3_up "$N3_DIR/servers" || { echo "StopLoss servers are not up: run 'bash office/start.sh n3' first (scoring is kept; it restarts the servers)"; exit 1; }
    bs=$(sed 's|/v1||g' "$N3_DIR/servers/api_bases.txt")
    PY scripts/n3_score.py --windows data/n3_control_windows.jsonl.gz --meta "$N3_DIR/model/windows.meta.json" \
       --servers "$bs" --out "$N3_DIR/control_scores.jsonl" && \
    PY scripts/n3_control.py eval data/n3_control_windows.jsonl.gz "$N3_DIR/control_scores.jsonl" results/n3_control ;;
  n3-status)
    p=$(cat "$W/n3.pid" 2>/dev/null); { [ -n "$p" ] && kill -0 "$p" 2>/dev/null && echo "N3 running (pid $p)"; } || echo "N3 not running"
    w=$(python3 -c "import json;print(json.load(open('$N3_DIR/model/windows.meta.json'))['windows'])" 2>/dev/null || echo "?")
    echo "scored: $(cat "$N3_DIR/scores.jsonl" 2>/dev/null | wc -l) of $w windows"
    nvidia-smi --query-gpu=index,utilization.gpu,memory.used --format=csv,noheader 2>/dev/null
    tail -n 5 "$W/n3.log" 2>/dev/null ;;
  *) echo "usage: bash office/start.sh [start|check|images|selftest|status|logs|stop|stop-all|n3|n3-status|n3-control] [campaign]"; exit 1 ;;
esac
