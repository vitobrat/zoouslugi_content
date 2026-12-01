"""Single-process ownership of a local creation store."""

import asyncio
import fcntl
import os
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

T = TypeVar("T")


async def run_store_operation(operation: Callable[..., T], *args: object) -> T:
    """Finish blocking store I/O before propagating lifespan cancellation.

    A cancelled migration must not outlive the process lock that protects it.
    """
    task = asyncio.create_task(asyncio.to_thread(operation, *args))
    cancelled = False
    while True:
        try:
            result = await asyncio.shield(task)
            break
        except asyncio.CancelledError:
            if task.cancelled():
                raise
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError
    return result


class StoreLock:
    """Hold an advisory process lock until every database operation is finished."""

    def __init__(self, store: Path) -> None:
        self._store = store
        self._descriptor: int | None = None

    def acquire(self) -> None:
        """Create the private store and fail fast if another server owns it."""
        self._store.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(
            self._store / ".server.lock",
            os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW,
            0o600,
        )
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BaseException:
            os.close(descriptor)
            raise
        self._descriptor = descriptor

    def release(self) -> None:
        """Release ownership only after the worker and database are closed."""
        if self._descriptor is not None:
            descriptor, self._descriptor = self._descriptor, None
            os.close(descriptor)
