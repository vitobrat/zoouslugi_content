#!/bin/sh
set -eu
MINIO_ROOT_USER="$(cat /run/secrets/root_id)"
MINIO_ROOT_PASSWORD="$(cat /run/secrets/root_key)"
: "${MINIO_ROOT_USER:?Empty storage identity}" "${MINIO_ROOT_PASSWORD:?Empty storage password}"
export MINIO_ROOT_USER MINIO_ROOT_PASSWORD
exec /opt/minio/minio server --quiet --address :9000 /objects
