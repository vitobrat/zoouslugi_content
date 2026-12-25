"""Run the single asynchronous workbench executor as a separate process."""

import asyncio
import fcntl
import logging
import os
import signal
from collections import Counter
from contextlib import asynccontextmanager, contextmanager, suppress
from pathlib import Path

from workbench.application.io import offload
from workbench.application.jobs import JobQueue
from workbench.application.ports import Executor, Job, RecoverableExecutor
from workbench.infrastructure.repository import SQLite
from workbench.migrate import store_path, wait_ready

LOG = logging.getLogger(__name__)


@contextmanager
def worker_lock(store: Path):
    """Refuse a second executor on the same local persistent volume."""
    store.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(store / ".worker.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("У этого хранилища уже есть фоновый исполнитель.") from error
        yield
    finally:
        os.close(fd)


class Worker:
    """Bound independent sessions by work class and preserve at-most-once claims."""

    GROUPS = ((("idea", "revise_idea", "plan_styles", "plan_content"), 10),
              (("plan_visuals", "creative", "chat"), 4))

    def __init__(self, store: Path, executor: Executor):
        self.store = Path(store)
        self.executor = executor
        self.queue = JobQueue(SQLite(self.store, worker=True))

    async def _execute(self, job: Job) -> None:
        try:
            result = await self.executor.execute(job.payload)
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            await self.queue.failed(job.id, "Сессия была прервана. Повторите вручную.")
            return
        except Exception as error:
            await self.queue.failed(job.id, str(error)[:2000] or "Исполнитель завершился с ошибкой.",
                                    getattr(error, "session_id", None))
            return
        try:
            await self.queue.completed(job.id, result)
        except (ValueError, TypeError) as error:
            session = result.get("session_id") if isinstance(result, dict) else None
            await self.queue.failed(job.id, str(error)[:2000] or "Некорректный результат.",
                                    session if isinstance(session, str) else None)

    @asynccontextmanager
    async def _ownership(self):
        with worker_lock(self.store):
            await wait_ready(self.store)
            if isinstance(self.executor, RecoverableExecutor):
                await offload(self.executor.clean_orphaned_attempts)
            await self.queue.recover()
            yield

    async def _loop(self, drain: bool) -> None:
        running = {}
        try:
            while True:
                for task in list(running):
                    if task.done():
                        del running[task]
                        task.result()
                counts = Counter(running.values())
                for kinds, limit in self.GROUPS:
                    for _ in range(limit - counts[kinds]):
                        job = await self.queue.claim(kinds)
                        if job is None:
                            break
                        running[asyncio.create_task(self._execute(job))] = kinds
                if not running:
                    if drain:
                        return
                    await asyncio.sleep(0.25)
                else:
                    await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED, timeout=0.25)
        except Exception:
            LOG.exception("Фоновый исполнитель остановлен. Неизвестные попытки не переотправляются.")
            raise
        finally:
            for task in running:
                task.cancel()
            await asyncio.gather(*running, return_exceptions=True)

    @asynccontextmanager
    async def background(self):
        """Expose a test lifespan only after acquiring ownership and recovering."""
        async with self._ownership():
            task = asyncio.create_task(self._loop(False))
            try:
                yield
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task

    async def run_until_idle(self) -> None:
        """Drain all admitted jobs and follow-up turns; useful with an injected executor."""
        async with self._ownership():
            await self._loop(True)

    async def run_forever(self) -> None:
        """Serve new commands until process shutdown."""
        from workbench.infrastructure.readiness import monitor
        from workbench.infrastructure.tracing import forward

        async with self._ownership():
            readiness = asyncio.create_task(monitor(self.store), name="worker-access-monitor")
            tasks = [readiness]
            if os.getenv("PI_TRACING") == "1":
                tasks.append(asyncio.create_task(forward(self.store / "attempts"), name="phoenix-export"))
            try:
                await self._loop(False)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)


def main() -> None:
    """Wire production MinIO and Pi only in the worker process."""
    from workbench.infrastructure.executor import PiExecutor
    from workbench.infrastructure.objects import from_env

    store = store_path()
    executor = PiExecutor(from_env(), store / "attempts")
    async def serve():
        task = asyncio.create_task(Worker(store, executor).run_forever())
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGTERM, task.cancel)
        try:
            with suppress(asyncio.CancelledError):
                await task
        finally:
            loop.remove_signal_handler(signal.SIGTERM)

    asyncio.run(serve())


if __name__ == "__main__":
    main()
