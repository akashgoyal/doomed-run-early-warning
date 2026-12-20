#!/usr/bin/env bash
# Everything the intervention experiment needs, packed on a machine WITH internet and loaded on a
# machine WITHOUT it (e.g. an office GPU instance that cannot download during the run).
#
#   bash scripts/offline_bundle.sh make   /big/disk/drw_bundle    # internet machine: Linux x86_64 + Docker
#   bash scripts/offline_bundle.sh verify /data/drw_bundle        # office machine: check every file's sha256
#   bash scripts/offline_bundle.sh load   /data/drw_bundle        # office machine: images, Python env, vLLM env
#
# Contents of the bundle:
#   images.tar.zst     the 110 task images, one `docker save` so shared layers are stored once (~60 GB)
#   model/             gpt-oss-20b weights from Hugging Face (~13 GB; ENGINE=llamacpp adds the GGUF)
#   wheels/            Python wheels for this repository (uv.lock), for Python 3.12 on manylinux x86_64
#   llama/             llama-server built with CUDA (ENGINE=llamacpp|both; for T4 / Turing GPUs), ~0.6 GB,
#                      and llama.cpp's convert_hf_to_gguf.py (llama/convert)
#   wheels-convert/    Python wheels for the converter (CPU torch), ~1 GB
#   wheels-vllm/       vLLM and its dependencies (torch, CUDA libraries; ~6-8 GB), pinned
#   python/            a standalone Python 3.12 and the uv binary
#   repo.bundle        this git repository (code, task metadata, pre-registration)
#   MANIFEST.txt, SHA256SUMS
#
# Settings (environment variables), for `make`:
#   MODEL=openai/gpt-oss-20b  REVISION=<HF commit; pin it>  VLLM_VERSION=<pin, e.g. 0.x.y>
#   ENGINE=vllm|llamacpp|both  GGUF=ggml-org/gpt-oss-20b-GGUF
#   TASKS=all | comma list of instance ids   SKIP=images,model,vllm,llama  (for partial bundles and tests)
#   LLAMA_TAG=<llama.cpp release, e.g. b7000>  CUDA_ARCHS="75;80;86;89"  (see scripts/build_llamacpp.sh)
#   T4 machine: ENGINE=llamacpp SKIP=vllm (vLLM does not run gpt-oss on T4)
#   Weights already on the office machine (e.g. basemodels/openai_gpt-oss-20b): add SKIP=model;
#   serve_replicas.sh finds them (MODEL_DIR) and converts them to GGUF once if needed.
# Disk on the internet machine: the images are pulled into Docker first (~150-250 GB) plus the bundle (~85 GB).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
MODEL=${MODEL:-openai/gpt-oss-20b}; ENGINE=${ENGINE:-vllm}; GGUF=${GGUF:-ggml-org/gpt-oss-20b-GGUF}
TASKS=${TASKS:-all}; SKIP=${SKIP:-}
skip() { [[ ",$SKIP," == *",$1,"* ]]; }

images_list() {  # the experiment's task images, from the committed task metadata
  (cd "$ROOT" && uv run --quiet python - "$TASKS" <<'EOF'
import sys
sys.path.insert(0, "scripts")
from run_experiment import load_tasks
t = load_tasks("data")
ids = list(t.index) if sys.argv[1] == "all" else sys.argv[1].split(",")
print("\n".join("IMAGE " + x for x in sorted({t.loc[i, "docker_image"] for i in ids})))
EOF
  ) | sed -n 's/^IMAGE //p'
}

make_bundle() {
  local B=$1; mkdir -p "$B"; B=$(cd "$B" && pwd)
  echo "bundle: $B"
  { echo "made $(date -u +%FT%TZ) on $(uname -m)"; echo "repo commit $(git -C "$ROOT" rev-parse HEAD)"
    echo "model $MODEL revision ${REVISION:-UNPINNED} engine $ENGINE vllm ${VLLM_VERSION:-UNPINNED} tasks $TASKS"; } > "$B/MANIFEST.txt"

  if ! skip images; then
    images_list > "$B/images.txt"; echo "images: $(wc -l < "$B/images.txt")"
    while read -r img; do
      docker image inspect "$img" > /dev/null 2>&1 || { echo "pull $img"; docker pull -q "$img" > /dev/null; }
    done < "$B/images.txt"
    echo "saving images (one archive, shared layers once)..."
    docker save $(cat "$B/images.txt") | zstd -T0 -3 -q -o "$B/images.tar.zst" -f
  fi

  if ! skip model; then
    local hf="uvx --from huggingface_hub[cli] hf"
    if [[ $ENGINE == vllm || $ENGINE == both ]]; then
      $hf download "$MODEL" ${REVISION:+--revision $REVISION} --exclude "original/*" "metal/*" \
        --local-dir "$B/model/$(basename "$MODEL")"
    fi
    if [[ $ENGINE == llamacpp || $ENGINE == both ]]; then
      $hf download "$GGUF" --include "*.gguf" --local-dir "$B/model/gguf"
    fi
  fi

  if [[ $ENGINE == llamacpp || $ENGINE == both ]] && ! skip llama; then
    bash "$ROOT/scripts/build_llamacpp.sh" "$B/llama"
    echo "llama.cpp $(cat "$B/llama/VERSION")" >> "$B/MANIFEST.txt"
    echo "wheels for the GGUF converter (to convert weights already on the office machine)..."
    uvx pip download -q -r "$B/llama/convert/requirements/requirements-convert_hf_to_gguf.txt" pyyaml tqdm \
      -d "$B/wheels-convert" --only-binary=:all: --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 \
      --implementation cp --python-version 3.12
  fi

  echo "python wheels for the repository..."
  (cd "$ROOT" && uv export --frozen --no-dev --no-hashes --no-emit-project -o "$B/requirements.txt" > /dev/null)
  uvx pip download -q -r "$B/requirements.txt" -d "$B/wheels" --only-binary=:all: \
    --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 --implementation cp --python-version 3.12
  uvx pip download -q hatchling editables -d "$B/wheels" --only-binary=:all: --python-version 3.12  # to install the repo itself
  if ! skip vllm; then
    echo "vLLM wheels..."
    uvx pip download -q "vllm${VLLM_VERSION:+==$VLLM_VERSION}" -d "$B/wheels-vllm" --only-binary=:all: \
      --platform manylinux2014_x86_64 --platform manylinux_2_28_x86_64 --implementation cp --python-version 3.12
  fi

  echo "standalone Python 3.12 and uv..."
  mkdir -p "$B/python"; uv python install 3.12 --install-dir "$B/python" > /dev/null; cp "$(command -v uv)" "$B/python/uv"
  git -C "$ROOT" bundle create "$B/repo.bundle" --all 2> /dev/null
  (cd "$B" && find . -type f ! -name SHA256SUMS -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS)
  du -sh "$B"; echo "done. Copy $B to the office machine, then run: bash scripts/offline_bundle.sh verify <dir> && ... load <dir>"
}

verify_bundle() { (cd "$1" && sha256sum --quiet -c SHA256SUMS) && echo "all $(wc -l < "$1/SHA256SUMS") files intact"; }

load_bundle() {
  local B; B=$(cd "$1" && pwd)
  verify_bundle "$B"
  if [ -f "$B/images.tar.zst" ]; then
    echo "loading task images into Docker (needs ~150-250 GB under $(docker info -f '{{.DockerRootDir}}'))..."
    zstd -dc "$B/images.tar.zst" | docker load -q | tail -1
    local n=0; while read -r img; do docker image inspect "$img" > /dev/null 2>&1 || { echo "MISSING $img"; n=$((n+1)); }; done < "$B/images.txt"
    [ $n = 0 ] && echo "all $(wc -l < "$B/images.txt") task images present" || { echo "$n image(s) missing"; exit 1; }
  fi
  local UV="$B/python/uv"; export UV_PYTHON_INSTALL_DIR="$B/python" UV_OFFLINE=1
  echo "Python environment for the repository (.venv, offline)..."
  (cd "$ROOT" && "$UV" venv -q --python 3.12 .venv && "$UV" pip install -q --python .venv --no-index \
     --find-links "$B/wheels" -r "$B/requirements.txt" && "$UV" pip install -q --python .venv --no-index --find-links "$B/wheels" --no-deps -e .)
  if [ -d "$B/wheels-vllm" ]; then
    echo "vLLM environment (runs/vllm-venv, offline)..."
    (cd "$ROOT" && "$UV" venv -q --python 3.12 runs/vllm-venv && "$UV" pip install -q --python runs/vllm-venv --no-index \
       --find-links "$B/wheels-vllm" vllm)
  fi
  if [ -d "$B/wheels-convert" ]; then
    echo "GGUF converter environment (runs/convert-venv, offline)..."
    (cd "$ROOT" && "$UV" venv -q --python 3.12 runs/convert-venv && "$UV" pip install -q --python runs/convert-venv --no-index \
       --find-links "$B/wheels-convert" -r "$B/llama/convert/requirements/requirements-convert_hf_to_gguf.txt" pyyaml tqdm)
  fi
  cat <<EOF
loaded. Before serving and running, in every shell:
  export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 LITELLM_LOCAL_MODEL_COST_MAP=True UV_OFFLINE=1
  export MODEL=$B/model/$(basename "$MODEL") VLLM_BIN=$ROOT/runs/vllm-venv/bin/vllm
For llama.cpp (T4 GPUs) instead:
  export ENGINE=llamacpp LLAMA_BIN=$B/llama/llama-server
  (weights: MODEL_DIR=basemodels/openai_gpt-oss-20b is found and converted once; or GGUF=<file.gguf>)
Then: bash scripts/serve_replicas.sh start "<gpu groups>"   (see docs/gpu_runbook.md)
EOF
}

case "${1:-}" in
  make) make_bundle "${2:?bundle dir}" ;; verify) verify_bundle "${2:?bundle dir}" ;; load) load_bundle "${2:?bundle dir}" ;;
  *) echo "usage: $0 make|verify|load <bundle dir>"; exit 1 ;;
esac
