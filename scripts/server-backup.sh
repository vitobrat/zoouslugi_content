#!/usr/bin/env bash
# Take one cold snapshot of both volumes and leave the services stopped.
set -euo pipefail
umask 077
out="$(realpath -m "${1:?destination .tar.gz required}")"
cd "$(dirname "$0")/.."
[[ ! -e "$out" && ! -e "$out.sha256" ]] || { echo "Backup exists." >&2; exit 1; }
mkdir -p "$(dirname "$out")"
tmp="$(mktemp "$out.XXXXXXXX")"
trap 'rm -f "$tmp"' EXIT
docker compose stop web worker
docker compose stop minio
docker compose --profile maintenance run --rm --no-deps -T archive sh -ec \
    "test -s /app/data/requests.sqlite && test -d /objects/.minio.sys && exec tar --one-file-system -C / -czf - app/data objects" > "$tmp"
gzip -t "$tmp"
hash="$(sha256sum < "$tmp")"
ln "$tmp" "$out"
echo "${hash%% *}" > "$out.sha256"
echo "Cold backup complete: $out. Services remain stopped; start with docker compose up -d."
