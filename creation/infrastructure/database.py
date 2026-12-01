"""SQLite connections and Alembic-backed schema initialization."""

import threading
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

PROJECT_ROOT = Path(__file__).resolve().parents[2]
MIGRATION_LOCK = threading.Lock()


def migrate(store: Path) -> None:
    """Apply versioned migrations without sharing Alembic globals across threads."""
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    url = URL.create("sqlite", database=str(store / "requests.sqlite"))
    config.set_main_option("sqlalchemy.url", url.render_as_string(hide_password=False).replace("%", "%%"))
    with MIGRATION_LOCK:
        command.upgrade(config, "head")


class Database:
    """An async SQLite engine and independent session factory for one store."""

    def __init__(self, store: Path) -> None:
        self.engine = create_async_engine(
            URL.create("sqlite+aiosqlite", database=str(store / "requests.sqlite")),
            connect_args={"timeout": 5},
        )
        event.listen(self.engine.sync_engine, "connect", self._configure_connection)
        self.sessions: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine, expire_on_commit=False,
        )

    async def close(self) -> None:
        """Close all pooled connections after generation and recovery finish."""
        await self.engine.dispose()

    @staticmethod
    def _configure_connection(connection: Any, record: Any) -> None:
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA busy_timeout=5000")
        finally:
            cursor.close()
