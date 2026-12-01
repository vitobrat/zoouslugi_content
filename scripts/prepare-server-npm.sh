#!/usr/bin/env bash
# Seed only Linux amd64 npm tarballs verified by the three application locks.
set -euo pipefail
cd "$(dirname "$0")/.."
out="$(realpath -m "${1:?new output directory required}")"
[[ "$(node -p "process.platform + process.arch")" == linuxx64 && "$(node -v)" == v24.15.0 ]]
test ! -e "$out"
mkdir -p "$(dirname "$out")"
tmp="$(mktemp -d "$(dirname "$out")/.npm-producer.XXXXXXXX")"
cleanup() { rm -rf "$tmp"; }
trap cleanup EXIT
mkdir -p "$tmp"/{home,frontend,cli,render/renderer,bundle}
cp frontend/package*.json "$tmp/frontend/"
cp deploy/cli/package*.json "$tmp/cli/"
cp package*.json "$tmp/render/"
cp renderer/package.json "$tmp/render/renderer/"
for group in frontend cli render; do
    env -i HOME="$tmp/home" PATH="$PATH" npm --prefix "$tmp/$group" ci --ignore-scripts \
        --no-audit --no-fund --maxsockets=6 --registry=https://registry.npmjs.org \
        --cache "$tmp/cache-$group"
    mkdir -p "$tmp/bundle/$group"
    mv "$tmp/cache-$group/_cacache" "$tmp/bundle/$group/"
done
mv "$tmp/bundle" "$out"
