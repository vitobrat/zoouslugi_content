#!/usr/bin/env bash
# Perform both logins directly on the worker's TTY, outside service logs.
set -euo pipefail
cd "$(dirname "$0")/.."
pi_ready() {
    docker compose exec -T -w /tmp worker pi auth check --provider openai-codex --no-refresh >/dev/null 2>&1
}
codex_ready() {
    docker compose exec -T -w /tmp worker codex login status 2>&1 | grep -Fxq "Logged in using ChatGPT"
}
case "${1:-check}" in
    login)
        pi_ready || scripts/server-auth.sh pi-login
        codex_ready || scripts/server-auth.sh codex-login
        exec scripts/server-auth.sh check ;;
    pi-login) exec docker compose exec -w /tmp worker pi auth login openai-codex --no-browser ;;
    codex-login) exec docker compose exec -w /tmp worker codex login --device-auth ;;
    pi-logout) exec docker compose exec -w /tmp worker pi auth logout openai-codex ;;
    codex-logout) exec docker compose exec -w /tmp worker codex logout ;;
    check)
        rc=0
        if pi_ready; then
            echo "Pi openai-codex: ready"
        else
            echo "Pi not ready: scripts/server-auth.sh pi-login"; rc=1
        fi
        if codex_ready; then
            echo "Codex ChatGPT: logged in"
        else
            echo "Codex not ready: scripts/server-auth.sh codex-login"; rc=1
        fi
        exit "$rc" ;;
    *) echo "Use login, check, pi-login, codex-login, pi-logout or codex-logout." >&2; exit 2 ;;
esac
