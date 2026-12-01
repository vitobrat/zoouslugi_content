#!/usr/bin/env bash
# Generate storage-only credentials once. Parent directory controls host access.
set -euo pipefail
umask 077
dst="${1:-.runtime/server-secrets}"
mkdir -p "$(dirname "$dst")"
mkdir -m 700 "$dst"
for key in root_id root_key app_id app_key; do
    n=20
    [[ "$key" != *_id ]] || n=10
    od -An -v -N"$n" -tx1 /dev/urandom | tr -d " \n" > "$dst/$key"
    # Compose local secrets bind-mount files as-is; service UID is 10001.
    chmod 444 "$dst/$key"
done
echo "Storage credentials created in a private directory: $dst"
