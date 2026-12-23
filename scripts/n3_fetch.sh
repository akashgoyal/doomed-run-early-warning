#!/usr/bin/env bash
# N3: download release n3-stoploss-v1 (built by .github/workflows/n3-stoploss.yml) into a folder:
# windows, the StopLoss LoRA, and the Q8_0 base model (joined from its parts). Every file is
# sha256-checked; files already there and correct are skipped, so a rerun resumes.
# A private repository needs a token with read access, found as for the task images
# (src/drw/github_images.py: GITHUB_TOKEN / GH_TOKEN, the clone's remote URL, gh, git's login); the
# token goes only to api.github.com (curl drops it on the redirect to GitHub's storage host).
# Usage: bash scripts/n3_fetch.sh <owner/repo> <tag> <out_dir>
set -euo pipefail
REPO=$1; TAG=$2; OUT=$3
SRC="$(cd "$(dirname "$0")/.." && pwd)/src"
URL=${N3_URL:-"https://github.com/$REPO/releases/download/$TAG"}
TOKEN=""
if [ -z "${N3_URL:-}" ]; then
  TOKEN=$(PYTHONPATH="$SRC" "${PYTHON:-python3}" -c "from drw.github_images import github_token as t; print(t() or '')" 2>/dev/null || true)
fi
mkdir -p "$OUT"; cd "$OUT"
CURL=(curl -fL --retry 6 --retry-delay 10 --retry-all-errors -sS)
if [ -n "$TOKEN" ]; then
  AUTH=(-H "Authorization: Bearer $TOKEN" -H "X-GitHub-Api-Version: 2022-11-28")
  "${CURL[@]}" "${AUTH[@]}" -H "Accept: application/vnd.github+json" \
    "https://api.github.com/repos/$REPO/releases/tags/$TAG" -o .assets.json
  asset_url() { "${PYTHON:-python3}" -c "import json,sys; print({a['name']:a['url'] for a in json.load(open('.assets.json'))['assets']}[sys.argv[1]])" "$1"; }
  get() { "${CURL[@]}" "${AUTH[@]}" -H "Accept: application/octet-stream" -C - -o "$1.part" "$(asset_url "$1")" && mv "$1.part" "$1"; }
  echo "downloading with a GitHub token (private repository)"
else
  get() { "${CURL[@]}" -C - -o "$1.part" "$URL/$1" && mv "$1.part" "$1"; }
fi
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
rm -f base-q8_0.gguf.part-* .assets.json
echo "all files present and checked in $OUT"
