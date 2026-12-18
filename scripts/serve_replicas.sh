#!/usr/bin/env bash
# Start one gpt-oss-20b server per GPU group on a multi-GPU Linux machine, check them, stop them.
#
#   bash scripts/serve_replicas.sh start "4 5 0,1 2,3"   # groups: a single 24 GB GPU, or a pair of 15 GB GPUs
#   bash scripts/serve_replicas.sh check                 # model id + a tool-call test on every server
#   bash scripts/serve_replicas.sh stop
#
# Each group becomes one server on port BASE_PORT+i, with the model split over the GPUs of the group
# (tensor parallel in vLLM, layer split in llama.cpp). The comma list for run_experiment.py
# --api-base is written to runs/servers/api_bases.txt; logs and versions go to runs/servers/.
#
# Settings (environment variables):
#   ENGINE=vllm|llamacpp   vllm needs Ampere or newer (L4, A10G, A100, ...); use llamacpp on T4 / Turing
#   MODEL=openai/gpt-oss-20b     REVISION=<HF commit, pin it>     MAX_LEN=131072     BASE_PORT=8000
#   VLLM_VERSION=<pin, e.g. 0.x.y>   GPU_UTIL=0.92   LLAMA_PARALLEL=2 (conversations per llama.cpp server)
#   GGUF=ggml-org/gpt-oss-20b-GGUF (llama.cpp weights, MXFP4 like the vLLM weights)
#   Offline (after scripts/offline_bundle.sh load): MODEL=<bundle>/model/gpt-oss-20b  VLLM_BIN=runs/vllm-venv/bin/vllm
#   GGUF=<path to .gguf> for llama.cpp. The server always reports the name openai/gpt-oss-20b (SERVED_NAME),
#   so run_experiment.py's --model stays hosted_vllm/openai/gpt-oss-20b whether MODEL is an HF id or a path.
# Prefix caching is on in both engines: an agent resends its whole conversation each call, and the
# server only computes the new tokens. Answers are never cached.
set -euo pipefail
ENGINE=${ENGINE:-vllm}; MODEL=${MODEL:-openai/gpt-oss-20b}; MAX_LEN=${MAX_LEN:-131072}
BASE_PORT=${BASE_PORT:-8000}; GPU_UTIL=${GPU_UTIL:-0.92}; LLAMA_PARALLEL=${LLAMA_PARALLEL:-2}
GGUF=${GGUF:-ggml-org/gpt-oss-20b-GGUF}; DIR=${DIR:-runs/servers}; SERVED_NAME=${SERVED_NAME:-openai/gpt-oss-20b}
VLLM_BIN=${VLLM_BIN:-}
mkdir -p "$DIR"

start() {
  local groups=($1); : > "$DIR/pids"; local bases=()
  { echo "engine=$ENGINE model=$MODEL revision=${REVISION:-unpinned} max_len=$MAX_LEN groups=$1 date=$(date -u +%FT%TZ)"
    nvidia-smi --query-gpu=index,name,memory.total,driver_version --format=csv; } > "$DIR/setup.txt"
  for i in "${!groups[@]}"; do
    local g=${groups[$i]} port=$((BASE_PORT + i)) n
    n=$(awk -F, '{print NF}' <<< "$g")
    if [ "$ENGINE" = vllm ]; then
      local pkg=vllm${VLLM_VERSION:+==$VLLM_VERSION} vllm_cmd
      if [ -n "$VLLM_BIN" ]; then vllm_cmd=("$VLLM_BIN"); else vllm_cmd=(uvx --from "$pkg" vllm); fi
      CUDA_VISIBLE_DEVICES=$g nohup "${vllm_cmd[@]}" serve "$MODEL" ${REVISION:+--revision $REVISION} \
        --served-model-name "$SERVED_NAME" \
        --port "$port" --tensor-parallel-size "$n" --max-model-len "$MAX_LEN" --gpu-memory-utilization "$GPU_UTIL" \
        --enable-prefix-caching --enable-auto-tool-choice --tool-call-parser openai --seed 0 \
        > "$DIR/server_$port.log" 2>&1 &
    else
      local src=(-hf "$GGUF"); [ -f "$GGUF" ] && src=(-m "$GGUF")
      CUDA_VISIBLE_DEVICES=$g nohup llama-server "${src[@]}" --alias "$SERVED_NAME" --port "$port" -ngl 999 --split-mode layer \
        --ctx-size $((MAX_LEN * LLAMA_PARALLEL)) --parallel "$LLAMA_PARALLEL" --jinja --seed 0 \
        > "$DIR/server_$port.log" 2>&1 &
    fi
    echo "$! $port $g" >> "$DIR/pids"; bases+=("http://localhost:$port/v1")
  done
  (IFS=,; echo "${bases[*]}") > "$DIR/api_bases.txt"
  echo "waiting for ${#groups[@]} server(s) to load (first start downloads ~13 GB of weights)..."
  for b in "${bases[@]}"; do
    for _ in $(seq 1 180); do curl -sf "${b%/v1}/health" > /dev/null && break; sleep 10; done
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

stop() { [ -f "$DIR/pids" ] && while read -r pid _; do kill "$pid" 2>/dev/null || true; done < "$DIR/pids"; echo stopped; }

case "${1:-}" in start) start "${2:?give GPU groups, e.g. \"0,1 2,3 4\"}" ;; check) check ;; stop) stop ;;
  *) echo "usage: $0 start \"<gpu groups>\" | check | stop"; exit 1 ;; esac
