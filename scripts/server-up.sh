#!/usr/bin/env bash
# Run from a checkout containing the prepared material bundle and storage secrets.
set -euo pipefail
cd "$(dirname "$0")/.."
docker compose config --quiet
if [[ "${1:-}" == "--build" ]]; then
    for service in minio web worker; do docker compose build "$service"; done
elif [[ $# != 0 ]]; then
    echo "Usage: scripts/server-up.sh [--build]" >&2
    exit 2
fi
docker compose up -d --wait --wait-timeout "${PI_WAIT_SECONDS:-240}"
docker compose ps -a
