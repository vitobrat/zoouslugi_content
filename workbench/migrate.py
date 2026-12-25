"""One-shot Compose migration and migration readiness gate."""

import asyncio
import fcntl
import os
import sqlite3
from pathlib import Path

from creation.infrastructure.database import migrate

ROOT = Path(__file__).resolve().parents[1]
HEAD = "0004_codex_selection"


def store_path() -> Path:
    """Resolve the same persistent volume in all processes."""
    return Path(os.getenv("PI_STUDIO_DATA", ROOT / "data")).resolve()


def upgrade(store: Path) -> None:
    """Serialize migrations across independent web and migration processes."""
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (store / ".migrations.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        migrate(store)


def ready(store: Path) -> bool:
    """Inspect the revision without creating or migrating a missing database."""
    uri = (store / "requests.sqlite").resolve().as_uri() + "?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True, timeout=1)
        try:
            row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
            return row is not None and row[0] == HEAD
        finally:
            connection.close()
    except sqlite3.OperationalError:
        return False


async def wait_ready(store: Path) -> None:
    """Permit the worker to start before the migration service is available."""
    while not await asyncio.to_thread(ready, store):
        await asyncio.sleep(0.5)


if __name__ == "__main__":
    upgrade(store_path())
