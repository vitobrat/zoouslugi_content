#!/usr/bin/env bash
# Pack a committed checkout and the curated publisher resources, never runtime credentials.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
out="$(realpath -m "${1:?path to new release .tar.gz required}")"
[[ ! -e "$out" && ! -e "${out}.sha256" ]]
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
folder="$scratch/pi-content-studio"
mkdir -p "$folder/.runtime" "$(dirname "$out")"
git archive HEAD | tar -xf - -C "$folder"
test -s "$folder/compose.yaml" || { echo "Commit the server package before making a release." >&2; exit 1; }
"$folder/scripts/prepare-server-materials.sh" "${2:-../zoouslugi_ai_rules}" "${3:-$HOME/.agents/skills}" \
    "$folder/.runtime/server-materials"
git rev-parse HEAD > "$folder/REVISION"
# Docker copies these files as root; unprivileged services must be able to read them.
# Keep the staging parent and the resulting archive private to the publisher.
chmod -R a+rX,go-w "$folder"
tar -C "$scratch" -czf "$scratch/release.tgz" pi-content-studio
# Do not overwrite another operator's release.
set -o noclobber
cat "$scratch/release.tgz" > "$out"
(cd "$(dirname "$out")"; sha256sum "$(basename "$out")") > "${out}.sha256"
echo "Server sources + authoring resources: $out"
