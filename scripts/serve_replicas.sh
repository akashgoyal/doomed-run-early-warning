#!/usr/bin/env bash
# Start one gpt-oss-20b server per GPU group on a multi-GPU Linux machine, check them, stop them.
#
#   bash scripts/serve_replicas.sh start "4 5 0,1 2,3"   # groups: a single 24 GB GPU, or a pair of 15 GB GPUs
#   bash scripts/serve_replicas.sh check                 # model id + a tool-call test on every server
#   bash scripts/serve_replicas.sh fit "0"                # does one server fit this GPU group? (load, test, stop)
#   bash scripts/serve_replicas.sh restart 8003          # restart one server with its saved command
#   bash scripts/serve_replicas.sh stop
#
# 12 GPUs, e.g. 8 x 15 GB as pairs + 4 x 24 GB alone: start "0,1 2,3 4,5 6,7 8 9 10 11" (8 servers).
# Each group becomes one server on port BASE_PORT+i, with the model split over the GPUs of the group
# (tensor parallel in vLLM, layer split in llama.cpp). The comma list for run_experiment.py
# --api-base is written to runs/servers/api_bases.txt; logs and versions go to runs/servers/.
#
# Settings (environment variables):
#   ENGINE=vllm|llamacpp   vllm needs Ampere or newer (L4, A10G, A100, ...); use llamacpp on T4 / Turing
#   MODEL=openai/gpt-oss-20b     REVISION=<HF commit, pin it>     MAX_LEN=131072     BASE_PORT=8000
#   VLLM_VERSION=<pin, e.g. 0.x.y>   GPU_UTIL=0.92   LLAMA_PARALLEL=2 (conversations per llama.cpp server)
#   GGUF=ggml-org/gpt-oss-20b-GGUF (llama.cpp weights, MXFP4 like the vLLM weights)
#   LLAMA_BIN=llama-server (offline: <bundle>/llama/llama-server)   LLAMA_EXTRA="<more llama-server flags>"
#   T4 x 8, 15 GB each: ENGINE=llamacpp LLAMA_PARALLEL=3 start "0,1 2,3 4,5 6,7" (4 servers, 12 conversations
#   at the full 131k context). One GPU per server does not fit 131k unless the KV cache is quantized
#   (LLAMA_EXTRA="-fa on -ctk q8_0 -ctv q8_0", LLAMA_PARALLEL=1): test it with `fit` before choosing it.
#   MODEL_DIR=basemodels/openai_gpt-oss-20b  weights already on the machine (default; see below)
#   Offline (after scripts/offline_bundle.sh load): MODEL=<bundle>/model/gpt-oss-20b  VLLM_BIN=runs/vllm-venv/bin/vllm
#   GGUF=<path to .gguf> for llama.cpp. The server always reports the name openai/gpt-oss-20b (SERVED_NAME),
#   so run_experiment.py's --model stays hosted_vllm/openai/gpt-oss-20b whether MODEL is an HF id or a path.
# Prefix caching is on in both engines: an agent resends its whole conversation each call, and the
# server only computes the new tokens. Answers are never cached.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
# Weights already on the machine: MODEL_DIR (default basemodels/openai_gpt-oss-20b), looked up as given,
# then under the repository, its parent folder and $HOME. Used for MODEL (vLLM) and GGUF (llama.cpp)
# unless those are set. A folder of safetensors only is converted to GGUF once for llama.cpp
# (scripts/prepare_gguf.sh -> runs/models/gpt-oss-20b.gguf).
MODEL_DIR=${MODEL_DIR:-basemodels/openai_gpt-oss-20b}
for c in "$MODEL_DIR" "$ROOT/$MODEL_DIR" "$ROOT/../$MODEL_DIR" "$HOME/$MODEL_DIR"; do
  [ -d "$c" ] && { MODEL_DIR=$(cd "$c" && pwd); break; }
done
LOCAL_HF=""; LOCAL_GGUF=""
if [ -d "$MODEL_DIR" ]; then
  cfg=$(find "$MODEL_DIR" -maxdepth 4 -name config.json ! -path "*/original/*" 2>/dev/null | head -1 || true)
  [ -n "$cfg" ] && ls "$(dirname "$cfg")"/*.safetensors > /dev/null 2>&1 && LOCAL_HF=$(dirname "$cfg")
  LOCAL_GGUF=$(find "$MODEL_DIR" -maxdepth 4 -name "*.gguf" -size +5G 2>/dev/null | head -1 || true)
fi
ENGINE=${ENGINE:-vllm}; MODEL=${MODEL:-${LOCAL_HF:-openai/gpt-oss-20b}}; MAX_LEN=${MAX_LEN:-131072}
BASE_PORT=${BASE_PORT:-8000}; GPU_UTIL=${GPU_UTIL:-0.92}; LLAMA_PARALLEL=${LLAMA_PARALLEL:-2}
GGUF=${GGUF:-${LOCAL_GGUF:-}}; DIR=${DIR:-runs/servers}; SERVED_NAME=${SERVED_NAME:-openai/gpt-oss-20b}
VLLM_BIN=${VLLM_BIN:-}; LLAMA_BIN=${LLAMA_BIN:-llama-server}; LLAMA_EXTRA=${LLAMA_EXTRA:-}
mkdir -p "$DIR"

resolve_gguf() {  # llama.cpp weights: GGUF if set; else convert the local safetensors once; else download
  [ -n "$GGUF" ] && return
  if [ -n "$LOCAL_HF" ]; then GGUF=$(bash "$ROOT/scripts/prepare_gguf.sh" "$LOCAL_HF" ${GGUF_OUT:+"$GGUF_OUT"}); else GGUF=ggml-org/gpt-oss-20b-GGUF; fi
}

start() {
  local groups=($1); : > "$DIR/pids"; local bases=()
  [ "$ENGINE" = vllm ] || resolve_gguf
  echo "engine $ENGINE, weights: $([ "$ENGINE" = vllm ] && echo "$MODEL" || echo "$GGUF")"
  { echo "engine=$ENGINE model=$MODEL gguf=$GGUF revision=${REVISION:-unpinned} max_len=$MAX_LEN groups=$1 date=$(date -u +%FT%TZ)"
    nvidia-smi --query-gpu=index,name,memory.total,driver_version --format=csv 2>/dev/null || true; } > "$DIR/setup.txt"
  for i in "${!groups[@]}"; do
    local g=${groups[$i]} port=$((BASE_PORT + i)) n
    n=$(awk -F, '{print NF}' <<< "$g")
    # the exact command is saved, so `restart <port>` and monitor_gpus.py --restart-dead reuse it
    if [ "$ENGINE" = vllm ]; then
      local pkg=vllm${VLLM_VERSION:+==$VLLM_VERSION} vllm_cmd
      if [ -n "$VLLM_BIN" ]; then vllm_cmd="$VLLM_BIN"; else vllm_cmd="uvx --from $pkg vllm"; fi
      cat > "$DIR/cmd_$port.sh" <<EOS
export CUDA_VISIBLE_DEVICES=$g
exec $vllm_cmd serve "$MODEL" ${REVISION:+--revision $REVISION} --served-model-name "$SERVED_NAME" \\
  --port $port --tensor-parallel-size $n --max-model-len $MAX_LEN --gpu-memory-utilization $GPU_UTIL \\
  --enable-prefix-caching --enable-auto-tool-choice --tool-call-parser openai --seed 0
EOS
    else
      local src="-hf $GGUF"; [ -f "$GGUF" ] && src="-m $GGUF"
      cat > "$DIR/cmd_$port.sh" <<EOS
export CUDA_VISIBLE_DEVICES=$g
exec $LLAMA_BIN $src --alias "$SERVED_NAME" --port $port -ngl 999 --split-mode layer \\
  --ctx-size $((MAX_LEN * LLAMA_PARALLEL)) --parallel $LLAMA_PARALLEL --jinja --seed 0 --metrics --slots $LLAMA_EXTRA
EOS
    fi
    nohup bash "$DIR/cmd_$port.sh" >> "$DIR/server_$port.log" 2>&1 &
    echo "$! $port $g" >> "$DIR/pids"; bases+=("http://localhost:$port/v1")
  done
  (IFS=,; echo "${bases[*]}") > "$DIR/api_bases.txt"
  echo "waiting for ${#groups[@]} server(s) to load (first start downloads ~13 GB of weights)..."
  for b in "${bases[@]}"; do
    local pid; pid=$(awk -v p="${b##*:}" 'p ~ "^"$2"/" {print $1}' "$DIR/pids")
    for _ in $(seq 1 180); do
      curl -sf "${b%/v1}/health" > /dev/null && break
      kill -0 "$pid" 2>/dev/null || { echo "server process exited: $b"; break; }   # e.g. out of GPU memory
      sleep 10
    done
    curl -sf "${b%/v1}/health" > /dev/null && echo "up: $b" || echo "NOT UP after 30 min: $b (see $DIR/server_${b##*:}.log)"
  done
  if [ "$ENGINE" = vllm ]; then
    { if [ -n "$VLLM_BIN" ]; then "$VLLM_BIN" --version; else uvx --from "vllm${VLLM_VERSION:+==$VLLM_VERSION}" vllm --version; fi
      [ -d "$MODEL" ] && (cd "$MODEL" && sha256sum *.safetensors config.json 2>/dev/null); } >> "$DIR/setup.txt" 2>/dev/null || true
  fi
  echo "api bases: $(cat "$DIR/api_bases.txt")"
  check
}

check() {
  local ok=1
  for b in $(tr , ' ' < "$DIR/api_bases.txt"); do
    local id tc
    id=$(curl -sf "$b/models" | python3 -c "import json,sys;print(json.load(sys.stdin)['data'][0]['id'])" 2>/dev/null || echo "?")
    tc=$(curl -sf -m 120 "$b/chat/completions" -H 'Content-Type: application/json' -d '{"model":"'"$id"'","temperature":0,"seed":0,
      "messages":[{"role":"user","content":"List the files in the current directory using the bash tool."}],
      "tools":[{"type":"function","function":{"name":"bash","description":"Run a shell command","parameters":{"type":"object",
      "properties":{"command":{"type":"string"}},"required":["command"]}}}]}' \
      | python3 -c "import json,sys;m=json.load(sys.stdin)['choices'][0]['message'];t=m.get('tool_calls') or [];print(t[0]['function']['arguments'] if t else 'NO TOOL CALL')" 2>/dev/null || echo "REQUEST FAILED")
    echo "$b  model=$id  tool call: $tc"
    case "$tc" in *command*) ;; *) ok=0 ;; esac
  done
  [ $ok = 1 ] && echo "all servers answer with tool calls" || { echo "CHECK FAILED: fix before running the experiment"; return 1; }
}

fit() {  # start one temporary server on port 8099 with the current settings; it allocates its full KV cache at load
  local d; d=$(mktemp -d)
  DIR=$d BASE_PORT=8099 start "$1" > "$d/out.txt" 2>&1 || true
  if grep -q "^up:" "$d/out.txt"; then
    echo "FITS: group $1 with MAX_LEN=$MAX_LEN LLAMA_PARALLEL=$LLAMA_PARALLEL ${LLAMA_EXTRA:+LLAMA_EXTRA=\"$LLAMA_EXTRA\"}"
    grep -E "^engine|^http.*tool call:|^CHECK|^all servers" "$d/out.txt" || true
    nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv -i "$1" 2>/dev/null || true
  else
    echo "DOES NOT FIT or failed to start: group $1. Last log lines:"; tail -15 "$d"/server_8099.log
  fi
  DIR=$d stop > /dev/null; sleep 5; rm -rf "$d"
}

restart() {
  local port=$1 line pid g
  line=$(awk -v p="$port" '$2==p' "$DIR/pids"); [ -n "$line" ] || { echo "no server on port $port in $DIR/pids"; return 1; }
  read -r pid _ g <<< "$line"
  kill "$pid" 2>/dev/null || true
  for _ in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || break; sleep 2; done
  kill -9 "$pid" 2>/dev/null || true
  echo "=== restart $(date -u +%FT%TZ) ===" >> "$DIR/server_$port.log"
  nohup bash "$DIR/cmd_$port.sh" >> "$DIR/server_$port.log" 2>&1 &
  local new=$!
  awk -v p="$port" -v n="$new" '$2==p{$1=n} {print}' "$DIR/pids" > "$DIR/pids.tmp" && mv "$DIR/pids.tmp" "$DIR/pids"
  echo "$(date -u +%FT%TZ) restarted port $port (gpus $g): pid $pid -> $new" | tee -a "$DIR/restarts.log"
  for _ in $(seq 1 180); do curl -sf "http://localhost:$port/health" > /dev/null && { echo "up: $port"; return 0; }; sleep 10; done
  echo "NOT UP after 30 min: $port (see $DIR/server_$port.log)"; return 1
}

stop() { [ -f "$DIR/pids" ] && while read -r pid _; do kill "$pid" 2>/dev/null || true; done < "$DIR/pids"; echo stopped; }

case "${1:-}" in start) start "${2:?give GPU groups, e.g. \"0,1 2,3 4\"}" ;; check) check ;; stop) stop ;;
  restart) restart "${2:?give the port}" ;; fit) fit "${2:?give one GPU group, e.g. 0 or 0,1}" ;;
  *) echo "usage: $0 start \"<gpu groups>\" | check | fit <group> | restart <port> | stop"; exit 1 ;; esac
