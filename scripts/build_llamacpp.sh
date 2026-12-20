#!/usr/bin/env bash
# Build llama.cpp's llama-server with CUDA as a self-contained folder (needed for T4 / Turing GPUs,
# where vLLM does not run gpt-oss).
#
#   bash scripts/build_llamacpp.sh <out dir>        # e.g. runs/llama, or <bundle>/llama
#
# Output: <out>/llama-server (wrapper that sets LD_LIBRARY_PATH), <out>/bin/, <out>/lib/ (CUDA
# runtime, cuBLAS, NCCL), <out>/convert/ (convert_hf_to_gguf.py + gguf-py), <out>/VERSION.
# Two ways (BUILD_MODE=auto picks docker if `docker info` works, else native):
#   docker  inside nvidia/cuda devel on Ubuntu 20.04 (glibc 2.31): runs on most Linux machines with only
#           the NVIDIA driver. Pulls ~11 GB.
#   native  on this machine with a CUDA toolkit from conda-forge (uses conda/mamba if present, else
#           installs Miniforge to runs/miniforge; ~4 GB). For a pod without Docker. Runs on this machine.
# Both need internet; no GPU is needed to build. ~20 min per CUDA architecture on 4 cores.
# Settings: LLAMA_TAG=<release tag, e.g. b7000; default: latest, recorded in VERSION>
#           CUDA_ARCHS="75;80;86;89" (75 = T4; fewer architectures build faster)
#           CUDA_IMAGE=nvidia/cuda:12.4.1-devel-ubuntu20.04 (docker)   CUDA_VERSION_NATIVE=12.4 (native)
#           EXTRA_CA=<CA bundle file, only behind a TLS-inspecting proxy; docker mode>
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:?output dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
REPO=https://github.com/ggml-org/llama.cpp
LLAMA_TAG=${LLAMA_TAG:-$(git ls-remote --tags "$REPO" | sed -n 's|.*refs/tags/\(b[0-9]*\)$|\1|p' | sort -t b -k2 -n | tail -1)}
CUDA_ARCHS=${CUDA_ARCHS:-75;80;86;89}; CUDA_IMAGE=${CUDA_IMAGE:-nvidia/cuda:12.4.1-devel-ubuntu20.04}
BUILD_MODE=${BUILD_MODE:-auto}
if [ "$BUILD_MODE" = auto ]; then if docker info > /dev/null 2>&1; then BUILD_MODE=docker; else BUILD_MODE=native; fi; fi
echo "building llama.cpp $LLAMA_TAG for CUDA architectures $CUDA_ARCHS ($BUILD_MODE)"

wrapper() {
  cat > "$OUT/llama-server" <<'EOF'
#!/usr/bin/env bash
# needs only the NVIDIA driver (libcuda) on the machine; CUDA runtime and cuBLAS are in ./lib
D=$(cd "$(dirname "$0")" && pwd)
export LD_LIBRARY_PATH="$D/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$D/bin/llama-server" "$@"
EOF
  chmod +x "$OUT/llama-server"
  cat "$OUT/VERSION"; du -sh "$OUT"
}

# Parallel compile jobs: what this container may really use, not the machine's CPU count. A pod often
# sees all host CPUs (nproc) but has a CPU quota and memory limit (cgroup); one CUDA compile job needs
# ~2-4 GB, so -j(nproc) can thrash the pod. BUILD_JOBS=<n> overrides.
build_jobs() {
  local cpus mem_kb lim q per jobs
  cpus=$(nproc)
  if [ -r /sys/fs/cgroup/cpu.max ]; then read -r q per < /sys/fs/cgroup/cpu.max
  elif [ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us ]; then q=$(cat /sys/fs/cgroup/cpu/cpu.cfs_quota_us); per=$(cat /sys/fs/cgroup/cpu/cpu.cfs_period_us); fi
  if [ -n "${q:-}" ] && [ "$q" != max ] && [ "$q" -gt 0 ] 2>/dev/null; then cpus=$(( (q + per - 1) / per )); fi
  mem_kb=$(awk '/MemAvailable/{print $2}' /proc/meminfo)
  for f in /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory/memory.limit_in_bytes; do
    if [ -r "$f" ]; then lim=$(cat "$f"); [ "$lim" != max ] && [ "$lim" -lt $((mem_kb * 1024)) ] 2>/dev/null && mem_kb=$((lim / 1024)); break; fi
  done
  jobs=$(( mem_kb / (4 * 1024 * 1024) ))
  [ "$jobs" -gt "$cpus" ] && jobs=$cpus
  [ "$jobs" -lt 1 ] && jobs=1
  echo "${BUILD_JOBS:-$jobs}"
}
JOBS=$(build_jobs)

if [ "$BUILD_MODE" = native ]; then
  CONDA=$(command -v mamba || command -v conda || true)
  if [ -z "$CONDA" ]; then
    if [ ! -x "$ROOT/runs/miniforge/bin/conda" ]; then
      echo "no conda/mamba: installing Miniforge to runs/miniforge"
      curl -fsSL -o "$ROOT/runs/miniforge.sh" https://github.com/conda-forge/miniforge/releases/latest/download/Miniforge3-Linux-x86_64.sh
      bash "$ROOT/runs/miniforge.sh" -b -p "$ROOT/runs/miniforge" > /dev/null
    fi
    CONDA=$ROOT/runs/miniforge/bin/conda
  fi
  ENV=$ROOT/runs/cuda-build; CV=${CUDA_VERSION_NATIVE:-12.4}; TMP=$ROOT/runs/llama-tmp
  PKGS=("cuda-version=$CV" cuda-nvcc cuda-cudart-dev libcublas-dev cuda-nvml-dev cmake make git "gxx_linux-64=11" "gcc_linux-64=11")
  # the pod's conda has Anaconda add-ons that print "Error while loading conda entry point" on every call
  # (harmless); keep them out of the log
  conda_quiet() { "$CONDA" "$@" 2> >(grep -v -e "Error while loading conda entry point" -e conda_pypi -e "Did you know" \
    -e "PyPI packages with conda" -e "using conda-pypi" -e "bit.ly" >&2); }
  CH=${CONDA_CHANNEL:-conda-forge}   # a company mirror of conda-forge, if conda-forge itself is blocked
  echo "CUDA $CV toolkit and compilers from $CH -> runs/cuda-build"
  if [ -x "$ENV/bin/nvcc" ]; then conda_quiet install -y -q -p "$ENV" --override-channels -c "$CH" "${PKGS[@]}" > /dev/null
  else conda_quiet create -y -q -p "$ENV" --override-channels -c "$CH" "${PKGS[@]}" > /dev/null; fi
  [ -d "$TMP/src" ] || git -c advice.detachedHead=false clone -q --depth 1 --branch "$LLAMA_TAG" "$REPO" "$TMP/src"
  # library archives are cheap to repack but an interrupted build can leave a broken one ("archive has
  # no index") that make then treats as up to date; compiled objects are kept
  [ -d "$TMP/build" ] && find "$TMP/build" -name '*.a' -delete
  echo "compiling llama-server with $JOBS parallel jobs (~20-60 min; progress: tail -f runs/llama-tmp/build.log)"
  echo "  (its [NN%] restarts from 0 when a build resumes; files already compiled are kept)"
  # a progress line every 5 min (CUDA files compiled, compile processes, free memory), so a stall shows in the log
  ( while sleep 300; do
      cu="$TMP/build/ggml/src/ggml-cuda/CMakeFiles/ggml-cuda.dir"   # the slow part; percent restarts on a resumed build
      done_n=$(find "$cu" -name '*.o' 2>/dev/null | wc -l)
      total_n=$(grep -hoE '^[^ #]+\.o:' "$cu/build.make" 2>/dev/null | sort -u | wc -l)
      echo "  build: CUDA files $done_n of $total_n compiled, $(pgrep -c -x 'cicc|ptxas|nvcc|cudafe\+\+|cc1plus'; true) compile processes, $(awk '/MemAvailable/{printf "%.0f", $2/1048576}' /proc/meminfo) GB free"
    done ) &
  PROG=$!
  stop_progress() { pkill -P "$PROG" 2>/dev/null || true; kill "$PROG" 2>/dev/null || true; }  # never fails (set -e)
  trap stop_progress EXIT
  conda_quiet run -p "$ENV" bash -euc "
    cmake -S '$TMP/src' -B '$TMP/build' -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES='$CUDA_ARCHS' -DBUILD_SHARED_LIBS=OFF \
      -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release \
      -DCUDAToolkit_ROOT='$ENV' -DCMAKE_CUDA_COMPILER='$ENV/bin/nvcc' -DCMAKE_CUDA_HOST_COMPILER=\"\$CXX\" > '$TMP/cmake.log'
    cmake --build '$TMP/build' --target llama-server -j $JOBS > '$TMP/build.log' 2>&1 || { tail -30 '$TMP/build.log'; exit 1; }"
  stop_progress
  echo "compiled; packing runs/llama"
  mkdir -p "$OUT/bin" "$OUT/lib" "$OUT/convert"
  cp "$TMP/build/bin/llama-server" "$OUT/bin/"
  # CUDA runtime, cuBLAS and the compiler's C++ runtime from the conda environment (driver gives libcuda)
  LD_LIBRARY_PATH=$ENV/lib ldd "$OUT/bin/llama-server" | awk '/=> \//{print $3}' \
    | grep -E "$ENV|libcublas|libcudart|libnccl|libgomp" | xargs -r -I{} cp -L {} "$OUT/lib/"
  cp -r "$TMP/src/convert_hf_to_gguf.py" "$TMP/src/conversion" "$TMP/src/gguf-py" "$TMP/src/requirements" "$OUT/convert/"
  echo "llama.cpp $LLAMA_TAG" > "$OUT/convert/VERSION"
  echo "llama.cpp $LLAMA_TAG cuda $CV (conda-forge) archs $CUDA_ARCHS native build $(date -u +%FT%TZ)" > "$OUT/VERSION"
  wrapper
  echo "build files left in runs/llama-tmp and runs/cuda-build (safe to delete)"
  exit 0
fi

CA_ARGS=(); [ -n "${EXTRA_CA:-}" ] && CA_ARGS=(-v "$EXTRA_CA:/ca.crt:ro" -e PIP_CERT=/ca.crt -e GIT_SSL_CAINFO=/ca.crt)
docker run --rm "${CA_ARGS[@]}" -v "$OUT:/out" -e TAG="$LLAMA_TAG" -e ARCHS="$CUDA_ARCHS" -e UID_GID="$(id -u):$(id -g)" "$CUDA_IMAGE" bash -euc '
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq && apt-get install -y -qq git build-essential python3-pip > /dev/null
  pip3 install -q "cmake>=3.28"
  git clone -q --depth 1 --branch "$TAG" https://github.com/ggml-org/llama.cpp /src
  cmake -S /src -B /b -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES="$ARCHS" -DBUILD_SHARED_LIBS=OFF \
    -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release > /dev/null
  cmake --build /b --target llama-server -j '"$JOBS"' 2>&1 | grep -E "error|Built target llama-server" || true
  mkdir -p /out/bin /out/lib
  cp /b/bin/llama-server /out/bin/
  # every CUDA / NCCL / OpenMP library it links to (the driver provides only libcuda.so.1)
  ldd /out/bin/llama-server | awk "/=> \\//{print \$3}" | grep -E "libcuda[^.]|libcublas|libnccl|libgomp|libcudart" | xargs -r -I{} cp -L {} /out/lib/
  # the GGUF converter, same llama.cpp version (for weights already on the office machine)
  mkdir -p /out/convert && cp -r /src/convert_hf_to_gguf.py /src/conversion /src/gguf-py /src/requirements /out/convert/
  echo "llama.cpp $TAG" > /out/convert/VERSION
  echo "llama.cpp $TAG cuda $CUDA_VERSION archs $ARCHS image ubuntu20.04 built $(date -u +%FT%TZ)" > /out/VERSION
  chown -R "$UID_GID" /out'
wrapper
