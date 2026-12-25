#!/usr/bin/env bash
# Executed over SSH. Only Docker, Compose and standard Linux tools are needed.
set -euo pipefail
umask 077
project="$1"
tag="$2"
shift 2
images=(pi-studio-{minio,web,portable,phoenix}:"$tag")
[[ $# == ${#images[@]} ]] || exit 1
expected="$(printf "%s\n" "$@")"
[[ "$(docker image inspect --format "{{.Id}}" "$@")" == "$expected" ]] || exit 1
for image in "${images[@]}"; do
    docker image tag "$1" "$image"
    shift
done
[[ "$(docker image inspect --format "{{.Id}}" "${images[@]}")" == "$expected" ]] || exit 1
root="$HOME/.local/share/$project"
mkdir -p "$root/releases"
cd "$root"
exec 9>.deploy-lock
flock -n 9 || { echo "Уже выполняется деплой." >&2; exit 1; }
if [[ ! -d secrets ]]; then
    containers="$(docker ps -aq --filter "label=com.docker.compose.project=$project")"
    volumes="$(docker volume ls -q --filter "name=^${project}_")"
    if [[ -n "$containers$volumes" || -e current ]]; then
        echo "Уже есть установка без её ключей хранилища. Остановка до изменения данных." >&2
        exit 1
    fi
fi

release="$root/releases/$tag"
if [[ ! -d "$release" ]]; then
    temp="$(mktemp -d "$root/releases/.new.XXXXXXXX")"
    cid="$(docker create --network none "${images[2]}")"
    trap 'docker rm -v "$cid" >/dev/null; rm -rf "$temp"' EXIT
    docker cp "$cid:/opt/studio/." "$temp/"
    docker rm -v "$cid" >/dev/null
    trap - EXIT
    printf "COMPOSE_PROJECT_NAME=%s\nPI_IMAGE_TAG=%s\nPI_SECRETS=../../secrets\n" "$project" "$tag" > "$temp/.env"
    mv -T "$temp" "$release"
fi
cd "$release"
unset COMPOSE_FILE COMPOSE_PROJECT_NAME PI_IMAGE_TAG PI_SECRETS
docker compose config --quiet
if [[ ! -d "$root/secrets" ]]; then
    scripts/server-secrets.sh "$root/secrets"
fi
for key in root_id root_key app_id app_key; do
    test -s "$root/secrets/$key" || { echo "Отсутствует ключ хранилища: $key" >&2; exit 1; }
done

# Test the host's nested namespaces before touching the running release.
docker run --rm --network none --init --cap-drop ALL --shm-size=1g \
    --security-opt no-new-privileges=true --security-opt seccomp=./deploy/worker-seccomp.json \
    --security-opt apparmor=unconfined --security-opt systempaths=unconfined \
    "${images[2]}" bash -ec "node tests/verify_reference_browser.mjs && python /opt/deploy/render-smoke/check.py"

if [[ -L "$root/current" && "$(readlink -f "$root/current")" != "$release" ]]; then
    (cd -P "$root/current"
     docker compose exec -T web python -c '
import sqlite3
db = sqlite3.connect("file:/app/data/requests.sqlite?mode=ro", uri=True)
if db.execute("SELECT 1 FROM wb_jobs WHERE status NOT IN (?, ?) LIMIT 1", ("ready", "failed")).fetchone():
    raise SystemExit("В студии есть незавершённые работы. Повторите деплой после завершения.")
' </dev/null)
fi
docker compose up -d --no-build --pull never --wait --wait-timeout 240
ln -sfn "$release" "$root/.next"
mv -Tf "$root/.next" "$root/current"
docker compose ps
