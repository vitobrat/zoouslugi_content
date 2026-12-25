#!/usr/bin/env bash
# Check a built release without launching any production services or model sessions.
set -euo pipefail
cd "$(dirname "$0")/.."
tag="$(<.runtime/portable/release)"
worker="pi-studio-portable:$tag"
tmp="$(mktemp -d)"
cid="$(docker create --network none "$worker")"
trap 'docker rm -v "$cid" >/dev/null; rm -rf "$tmp"' EXIT
docker cp "$cid:/opt/studio/." "$tmp/"
test -s "$tmp/install.sh"
(
    cd "$tmp"
    PI_IMAGE_TAG="$tag" docker compose --profile maintenance config --format json | python -c '
import json
import sys
config = json.load(sys.stdin)
services = config["services"]
assert all("build" not in service for service in services.values())
assert all(m["type"] == "volume" for m in services["worker"]["volumes"])
assert all(p["host_ip"] == "127.0.0.1" for s in services.values() for p in s.get("ports", []))
assert all(m["source"] not in {"pi_auth", "codex_auth"} for s in ("web", "minio", "phoenix")
           for m in services[s]["volumes"])
'
)
docker run --rm --network none -i "$worker" python - <<'PY'
from pathlib import Path

for name in ("/app/data", "/home/studio/.pi/agent", "/home/studio/.codex"):
    assert not list(Path(name).iterdir()), name
for name in ("/app/.env", "/app/.git", "/run/secrets", "/app/.runtime/server-secrets"):
    assert not Path(name).exists(), name
assert len(list(Path("/home/studio/.agents/skills").glob("*/SKILL.md"))) == 8
for name in ("/zoouslugi_ai_rules/project_essence.md", "/app/.runtime/browser.json",
             "/app/content_skills/advertising-creative-ru/references/local-example.jpg"):
    assert Path(name).read_bytes(), name
print("Portable release: no source mounts or build steps, empty credentials, bundled resources.")
PY
