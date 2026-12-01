#!/bin/sh
# Build the final upstream community release with the Go toolchain in Dockerfile.
set -eu
out="${1:?absolute output directory required}"
case "$out" in /*) ;; *) exit 2 ;; esac
commit=9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a
src="$(mktemp -d)"
trap 'rm -rf "$src"' EXIT
cd "$src"
curl --retry 3 -fsSL "https://codeload.github.com/minio/minio/tar.gz/$commit" -o source.tgz
echo "45521908307306e925c98d629e1c17d78c8b72b6ee242b1bfb1409f7d8ee5841  source.tgz" | sha256sum -c -
tar -xzf source.tgz --strip-components=1
export CGO_ENABLED=0 GOTOOLCHAIN=local
test "$(go env GOVERSION)" = "go1.24.8"
mkdir -p "$out"
pkg=github.com/minio/minio/cmd
go build -p 2 -mod=readonly -trimpath -buildvcs=false -tags kqueue \
    -ldflags "-s -w -X $pkg.Version=2025-10-15T17:29:55Z -X $pkg.ReleaseTag=RELEASE.2025-10-15T17-29-55Z -X $pkg.CommitID=$commit -X $pkg.ShortCommitID=9e49d5e7a648" \
    -o "$out/minio" .
cp LICENSE "$out/LICENSE"
"$out/minio" --version
