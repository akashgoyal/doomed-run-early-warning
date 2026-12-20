#!/usr/bin/env bash
# Copy the experiment's 110 task images from Docker Hub into your registry (e.g. Artifactory).
# Needs only python3 (3.8+, no packages, no Docker). Run it on a machine that reaches both Docker Hub
# and your registry (often a laptop on the company VPN); it can be stopped and rerun at any time.
#
#   bash office/copy_images.sh artifactory.company.com/docker-local          # straight across
#   bash office/copy_images.sh dir:/big/disk/drw-images                      # step 1: Docker Hub -> folder
#   FROM=dir:/big/disk/drw-images bash office/copy_images.sh artifactory.company.com/docker-local   # step 2
#
# Login for your registry: office/secrets.env (DRW_REGISTRY_USER, DRW_REGISTRY_PASSWORD = API key), or
# export them. Optional Docker Hub login (higher download limit): DOCKERHUB_USER, DOCKERHUB_TOKEN.
# Then, on the pod: IMAGE_MIRROR=<the same target> in office/config.env, and `bash office/start.sh images`.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
[ $# -ge 1 ] || { sed -n 2,13p "$0"; exit 1; }
if [ -f "$ROOT/office/secrets.env" ]; then set -a; . "$ROOT/office/secrets.env"; set +a; fi
PY=$(command -v python3 || command -v python) || { echo "python3 not found"; exit 1; }
PYTHONPATH="$ROOT/src" exec "$PY" -m drw.registry_copy --to "$1" --from "${FROM:-registry-1.docker.io}" \
  --workers "${WORKERS:-3}" "${@:2}"
