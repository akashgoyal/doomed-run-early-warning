#!/usr/bin/env bash
# Build llama.cpp's llama-server with CUDA inside Docker, as a self-contained folder that runs on an
# offline machine with only the NVIDIA driver installed (needed for T4 / Turing GPUs, where vLLM
# does not run gpt-oss).
#
#   bash scripts/build_llamacpp.sh <out dir>        # e.g. /big/disk/drw_bundle/llama
#
# Output: <out>/llama-server (wrapper that sets LD_LIBRARY_PATH), <out>/bin/, <out>/lib/ (CUDA
# runtime, cuBLAS, NCCL), <out>/convert/ (convert_hf_to_gguf.py + gguf-py), <out>/VERSION. Built on Ubuntu 20.04 (glibc 2.31) so it runs on 20.04 and newer.
# Needs: Docker and internet (pulls nvidia/cuda devel, ~11 GB unpacked; ~20 min per CUDA architecture on 4 cores). No GPU needed to build.
# Settings: LLAMA_TAG=<release tag, e.g. b7000; default: latest, recorded in VERSION>
#           EXTRA_CA=<CA bundle file, only behind a TLS-inspecting proxy>
#           CUDA_ARCHS="75;80;86;89" (75 = T4; fewer architectures build faster)   CUDA_IMAGE=nvidia/cuda:12.4.1-devel-ubuntu20.04
set -euo pipefail
OUT=${1:?output dir}; mkdir -p "$OUT"; OUT=$(cd "$OUT" && pwd)
REPO=https://github.com/ggml-org/llama.cpp
LLAMA_TAG=${LLAMA_TAG:-$(git ls-remote --tags "$REPO" | sed -n 's|.*refs/tags/\(b[0-9]*\)$|\1|p' | sort -t b -k2 -n | tail -1)}
CUDA_ARCHS=${CUDA_ARCHS:-75;80;86;89}; CUDA_IMAGE=${CUDA_IMAGE:-nvidia/cuda:12.4.1-devel-ubuntu20.04}
echo "building llama.cpp $LLAMA_TAG for CUDA architectures $CUDA_ARCHS in $CUDA_IMAGE"
CA_ARGS=(); [ -n "${EXTRA_CA:-}" ] && CA_ARGS=(-v "$EXTRA_CA:/ca.crt:ro" -e PIP_CERT=/ca.crt -e GIT_SSL_CAINFO=/ca.crt)
docker run --rm "${CA_ARGS[@]}" -v "$OUT:/out" -e TAG="$LLAMA_TAG" -e ARCHS="$CUDA_ARCHS" -e UID_GID="$(id -u):$(id -g)" "$CUDA_IMAGE" bash -euc '
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq && apt-get install -y -qq git build-essential python3-pip > /dev/null
  pip3 install -q "cmake>=3.28"
  git clone -q --depth 1 --branch "$TAG" https://github.com/ggml-org/llama.cpp /src
  cmake -S /src -B /b -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES="$ARCHS" -DBUILD_SHARED_LIBS=OFF \
    -DGGML_NATIVE=OFF -DLLAMA_CURL=OFF -DLLAMA_BUILD_TESTS=OFF -DCMAKE_BUILD_TYPE=Release > /dev/null
  cmake --build /b --target llama-server -j "$(nproc)" 2>&1 | grep -E "error|Built target llama-server" || true
  mkdir -p /out/bin /out/lib
  cp /b/bin/llama-server /out/bin/
  # every CUDA / NCCL / OpenMP library it links to (the driver provides only libcuda.so.1)
  ldd /out/bin/llama-server | awk "/=> \\//{print \$3}" | grep -E "libcuda[^.]|libcublas|libnccl|libgomp|libcudart" | xargs -r -I{} cp -L {} /out/lib/
  # the GGUF converter, same llama.cpp version (for weights already on the office machine)
  mkdir -p /out/convert && cp -r /src/convert_hf_to_gguf.py /src/conversion /src/gguf-py /src/requirements /out/convert/
  echo "llama.cpp $TAG" > /out/convert/VERSION
  echo "llama.cpp $TAG cuda $CUDA_VERSION archs $ARCHS image ubuntu20.04 built $(date -u +%FT%TZ)" > /out/VERSION
  chown -R "$UID_GID" /out'
cat > "$OUT/llama-server" <<'EOF'
#!/usr/bin/env bash
# needs only the NVIDIA driver (libcuda) on the machine; CUDA runtime and cuBLAS are in ./lib
D=$(cd "$(dirname "$0")" && pwd)
export LD_LIBRARY_PATH="$D/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
exec "$D/bin/llama-server" "$@"
EOF
chmod +x "$OUT/llama-server"
cat "$OUT/VERSION"; du -sh "$OUT"
