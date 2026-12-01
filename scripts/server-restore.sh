#!/usr/bin/env bash
# Restore a trusted cold backup to a separate, empty compose project.
set -euo pipefail
archive="$(realpath -e "${1:?backup .tar.gz required}")"
project="${2:?new isolated compose project name required}"
[[ "$project" =~ ^[a-z0-9][a-z0-9_-]*$ && "$project" != pi-studio ]] || {
    echo "Use a new compose project name." >&2; exit 2; }
cd "$(dirname "$0")/.."
actual="$(sha256sum < "$archive")"
[[ "${actual%% *}" == "$(cat "$archive.sha256")" ]] || { echo "Backup digest mismatch." >&2; exit 1; }
existing="$(docker compose -p "$project" ps -aq)"
[[ -z "$existing" ]] || { echo "Destination project already has containers." >&2; exit 1; }
docker compose -p "$project" --profile maintenance run --rm --no-deps -T archive sh -ec \
    "test -z \"\$(ls -A /app/data)\" && test -z \"\$(ls -A /objects)\" && tar --no-same-owner -C / -xzf - && test -s /app/data/requests.sqlite && test -d /objects/.minio.sys" < "$archive"
echo "Restored into $project. Start its web service on a different loopback port."
