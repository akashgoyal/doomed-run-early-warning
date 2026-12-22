#!/usr/bin/env bash
# N3: download release n3-stoploss-v1 (built by .github/workflows/n3-stoploss.yml) into a folder:
# windows, the StopLoss LoRA, and the Q8_0 base model (joined from its parts). Every file is
# sha256-checked; files already there and correct are skipped, so a rerun resumes.
# Usage: bash scripts/n3_fetch.sh <owner/repo> <tag> <out_dir>
set -euo pipefail
REPO=$1; TAG=$2; OUT=$3
URL=${N3_URL:-"https://github.com/$REPO/releases/download/$TAG"}
mkdir -p "$OUT"; cd "$OUT"
get() { curl -fL --retry 6 --retry-delay 10 --retry-all-errors -sS -C - -o "$1.part" "$URL/$1" && mv "$1.part" "$1"; }
get SHA256SUMS
ok() { grep " $1\$" SHA256SUMS | sha256sum -c --status 2>/dev/null; }
for f in $(awk '{print $2}' SHA256SUMS); do
  if [ "$f" != "${f#base-q8_0.gguf.part-}" ] && [ -f base-q8_0.gguf ] && sha256sum -c --status base-q8_0.gguf.sha256 2>/dev/null; then continue; fi
  ok "$f" && { echo "ok   $f"; continue; }
  echo "get  $f"; rm -f "$f"; get "$f"
  ok "$f" || { echo "checksum failed: $f" >&2; exit 1; }
done
if ! { [ -f base-q8_0.gguf ] && sha256sum -c --status base-q8_0.gguf.sha256; }; then
  echo "joining base-q8_0.gguf"; cat base-q8_0.gguf.part-* > base-q8_0.gguf
  sha256sum -c --status base-q8_0.gguf.sha256 || { echo "joined model checksum failed" >&2; exit 1; }
fi
rm -f base-q8_0.gguf.part-*
echo "all files present and checked in $OUT"
