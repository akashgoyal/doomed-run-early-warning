#!/usr/bin/env bash
# Make a GGUF file for llama.cpp from gpt-oss-20b weights already on the machine (Hugging Face
# safetensors folder), offline. Needed on T4 GPUs, where the model runs in llama.cpp, not vLLM.
#
#   bash scripts/prepare_gguf.sh basemodels/openai_gpt-oss-20b            # -> runs/models/gpt-oss-20b.gguf
#   bash scripts/prepare_gguf.sh <hf model dir> <out.gguf>
#
# If the folder already holds a .gguf file, that file is used and nothing is converted.
# The MXFP4 expert weights are kept as MXFP4 (as in ggml-org/gpt-oss-20b-GGUF); other tensors use
# CONVERT_OUTTYPE (default f16: T4 has no bf16). Takes ~5-15 min on CPU and ~13 GB of disk.
# Converter: llama.cpp's convert_hf_to_gguf.py, from <bundle>/llama/convert (CONVERT_DIR) and the Python
# environment runs/convert-venv, both set up by scripts/offline_bundle.sh (make, then load).
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
SRC=${1:?hf model dir}; OUT=${2:-$ROOT/runs/models/gpt-oss-20b.gguf}
CONVERT_DIR=${CONVERT_DIR:-${LLAMA_BIN:+$(dirname "$LLAMA_BIN")/convert}}
CONVERT_DIR=${CONVERT_DIR:-$ROOT/runs/llama-convert}; PY=${CONVERT_PY:-$ROOT/runs/convert-venv/bin/python}
CONVERT_OUTTYPE=${CONVERT_OUTTYPE:-f16}

have=$(find "$SRC" -maxdepth 4 -name "*.gguf" -size +5G 2>/dev/null | head -1 || true)
if [ -n "$have" ]; then echo "$have"; exit 0; fi
if [ -s "$OUT" ]; then echo "$OUT"; exit 0; fi
cfg=$(find "$SRC" -maxdepth 4 -name config.json ! -path "*/original/*" 2>/dev/null | head -1 || true)
[ -n "$cfg" ] || { echo "no config.json under $SRC: not a Hugging Face model folder" >&2; exit 1; }
HF=$(dirname "$cfg")
ls "$HF"/*.safetensors > /dev/null 2>&1 || { echo "no .safetensors files in $HF" >&2; exit 1; }
[ -f "$CONVERT_DIR/convert_hf_to_gguf.py" ] || { echo "converter not found in $CONVERT_DIR (set CONVERT_DIR or LLAMA_BIN)" >&2; exit 1; }
[ -x "$PY" ] || { echo "converter Python $PY missing (offline_bundle.sh load creates runs/convert-venv)" >&2; exit 1; }
mkdir -p "$(dirname "$OUT")"
echo "converting $HF -> $OUT (outtype $CONVERT_OUTTYPE)..." >&2
PYTHONPATH="$CONVERT_DIR/gguf-py${PYTHONPATH:+:$PYTHONPATH}" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 \
  "$PY" "$CONVERT_DIR/convert_hf_to_gguf.py" "$HF" --outfile "$OUT.part" --outtype "$CONVERT_OUTTYPE" >&2
mv "$OUT.part" "$OUT"
{ echo "source $HF"; (cd "$HF" && sha256sum config.json *.safetensors); echo "converter $(cat "$CONVERT_DIR/VERSION" 2>/dev/null || echo unknown) outtype $CONVERT_OUTTYPE"
  sha256sum "$OUT"; } > "$OUT.info"
echo "$OUT"
