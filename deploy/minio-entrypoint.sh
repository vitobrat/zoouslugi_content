#!/bin/sh
set -eu
export MINIO_ROOT_USER="$(cat /run/secrets/root_id)"
export MINIO_ROOT_PASSWORD="$(cat /run/secrets/root_key)"
test -n "$MINIO_ROOT_USER" && test -n "$MINIO_ROOT_PASSWORD"
exec /opt/minio/minio server --quiet --address :9000 /objects
