"""Publish CLI login status to the web process without sharing credential volumes."""

import asyncio
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

UNKNOWN = {"pi": "unknown", "codex": "unknown"}


def _login_check(command: list[str], expected: str | None = None) -> str:
    """Run a local login check; never log or return CLI output."""
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG") if k in os.environ}
    try:
        result = subprocess.run(command, cwd="/tmp", env=env, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    if result.returncode:
        return "missing"
    if expected and expected.encode() not in (result.stdout + result.stderr).splitlines():
        return "missing"
    return "ready"


def read_status(store: Path) -> dict:
    """Read only a recent, allowlisted snapshot, never the owner's auth files."""
    try:
        path = store / ".worker-access.json"
        if time.time() - path.stat().st_mtime > 180:
            return dict(UNKNOWN)
        obj = json.loads(path.read_text())
        return {k: obj[k] if obj[k] in {"ready", "missing"} else "unknown" for k in UNKNOWN}
    except (OSError, ValueError, KeyError, TypeError):
        return dict(UNKNOWN)


def _publish(store: Path, obj: dict) -> None:
    with tempfile.NamedTemporaryFile(dir=store, mode="w", delete=False) as handle:
        json.dump(obj, handle)
        temp = Path(handle.name)
    try:
        temp.replace(store / ".worker-access.json")
    finally:
        temp.unlink(missing_ok=True)


async def monitor(store: Path) -> None:
    """Refresh operator hints; this does not dispatch model requests or gate work."""
    while True:
        pi, codex = await asyncio.gather(
            asyncio.to_thread(_login_check, ["pi", "auth", "check", "--provider", "openai-codex", "--no-refresh"]),
            asyncio.to_thread(_login_check, ["codex", "login", "status"], "Logged in using ChatGPT"),
        )
        try:
            await asyncio.to_thread(_publish, store, {"pi": pi, "codex": codex})
        except OSError:
            pass
        await asyncio.sleep(60)
