#!/usr/bin/env bash
# Perform both logins directly on the worker's TTY, outside service logs.
set -euo pipefail
cd "$(dirname "$0")/.."
case "${1:-check}" in
    pi-login) exec docker compose exec -w /tmp worker pi auth login openai-codex --no-browser ;;
    codex-login) exec docker compose exec -w /tmp worker codex login --device-auth ;;
    pi-logout) exec docker compose exec -w /tmp worker pi auth logout openai-codex ;;
    codex-logout) exec docker compose exec -w /tmp worker codex logout ;;
    check)
        rc=0
        if docker compose exec -T -w /tmp worker pi auth check --provider openai-codex --no-refresh >/dev/null 2>&1; then
            echo "Pi openai-codex: ready"
        else
            echo "Pi not ready: scripts/server-auth.sh pi-login"; rc=1
        fi
        if docker compose exec -T -w /tmp worker codex login status 2>&1 | grep -Fxq "Logged in using ChatGPT"; then
            echo "Codex ChatGPT: logged in"
        else
            echo "Codex not ready: scripts/server-auth.sh codex-login"; rc=1
        fi
        exit "$rc" ;;
    *) echo "Use check, pi-login, codex-login, pi-logout or codex-logout." >&2; exit 2 ;;
esac
