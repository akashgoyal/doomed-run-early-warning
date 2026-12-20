#!/usr/bin/env bash
# Download the prebuilt llama-server (see .github/workflows/build-llama-server.yml) instead of compiling.
#   bash scripts/fetch_llama_prebuilt.sh <owner/repo> <release, e.g. llama-b13546-sm75> <out dir>
# Checks the sha256 and that the server loads on this machine. Exit code 1 = not available / not usable
# (the caller then compiles instead).
set -uo pipefail
REPO=$1; REL=$2; OUT=$3
TAG=${REL#llama-}; TAG=${TAG%-sm75}
F="llama-server-${TAG}-sm75-linux-x64.tar.gz"
URL="https://github.com/$REPO/releases/download/$REL"
TMP=$(mktemp -d "${TMPDIR:-/tmp}/llama-dl.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
curl -fsSL --retry 3 -o "$TMP/$F.sha256" "$URL/$F.sha256" || { echo "no prebuilt llama-server at $URL"; exit 1; }
echo "downloading prebuilt llama-server ($REL)"
curl -fsSL --retry 3 -o "$TMP/$F" "$URL/$F" || { echo "download failed"; exit 1; }
(cd "$TMP" && sha256sum -c --quiet "$F.sha256") || { echo "sha256 check failed"; exit 1; }
mkdir -p "$TMP/x" && tar -C "$TMP/x" -xzf "$TMP/$F" || exit 1
"$TMP/x/llama/llama-server" --version > "$TMP/v.txt" 2>&1 || { echo "prebuilt llama-server does not run here:"; tail -3 "$TMP/v.txt"; exit 1; }
grep -i "version" "$TMP/v.txt" | head -1
rm -rf "$OUT" && mkdir -p "$(dirname "$OUT")" && mv "$TMP/x/llama" "$OUT" && echo "prebuilt llama-server -> $OUT"
