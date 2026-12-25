"""Exercise worker isolation when a separate SQLite writer holds the database."""

import asyncio
import sqlite3
import threading
import time
from contextlib import closing
from uuid import uuid4

import pytest

from workbench.application.services import Workbench
from workbench.infrastructure import repository
from workbench.infrastructure.repository import SQLite
from workbench.migrate import upgrade
from workbench.worker import Worker


@pytest.mark.parametrize("phase", ["complete", "claim", "fail"])
def test_busy_writer_does_not_cancel_unrelated_session(tmp_path, monkeypatch, phase):
    """Keep the other slot alive even after exhausting one SQLite retry cycle."""
    upgrade(tmp_path)
    observed = threading.Event()
    classify = repository._busy
    errors = []

    def observe(error):
        busy = classify(error)
        if busy:
            errors.append(error.sqlite_errorname)
            if len(errors) == repository.BUSY_ATTEMPTS:
                observed.set()
        return busy

    monkeypatch.setattr(repository, "_busy", observe)

    async def scenario(writer):
        key = str(uuid4())
        api = Workbench(SQLite(tmp_path), None)
        await api.create(key, "carousel", "Две позиции", [], idea_count=2)
        entered, resume, settle = asyncio.Event(), asyncio.Event(), asyncio.Event()
        calls, cancelled = [], []

        class Executor:
            async def execute(self, job):
                slot = job["slot"]
                calls.append((slot, job["id"]))
                if len(calls) == (1 if phase == "claim" else 2):
                    entered.set()
                try:
                    if slot == 1:
                        await resume.wait()
                    else:
                        await settle.wait()
                        if phase == "fail":
                            raise ValueError("Отказ второй позиции")
                except asyncio.CancelledError:
                    cancelled.append(slot)
                    raise
                return {"session_id": job["id"], "title": f"Идея {slot}",
                        "description": "Сценарий", "steps": ["Обложка"]}

        worker = Worker(tmp_path, Executor())
        if phase == "claim":
            claim = worker.queue.claim

            async def pause_before_second(kinds):
                job = await claim(kinds)
                if job and job.payload["slot"] == 1:
                    writer.execute("BEGIN IMMEDIATE")
                return job

            monkeypatch.setattr(worker.queue, "claim", pause_before_second)

        task = asyncio.create_task(worker.run_until_idle())
        failure = None
        try:
            await asyncio.wait_for(entered.wait(), 5)
            if phase != "claim":
                writer.execute("BEGIN IMMEDIATE")
            start = time.monotonic()
            settle.set()
            assert await asyncio.to_thread(observed.wait, 15), errors
            writer.rollback()
            release = time.monotonic()
            # Keep slot one active until the disputed transaction has settled.
            if phase == "claim":
                predicate = lambda: len(calls) == 2
            else:
                predicate = lambda: writer.execute(
                    "SELECT count(*) FROM wb_jobs WHERE status IN (?,?)", ("ready", "failed"),
                ).fetchone()[0] == 1
            async with asyncio.timeout(8):
                while not task.done() and not predicate():
                    await asyncio.wait([task], timeout=0.01)
                resume.set()
                try:
                    await task
                except sqlite3.OperationalError as error:
                    failure = error
        finally:
            writer.rollback()
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        def rows():
            return writer.execute("SELECT id,status,session_id FROM wb_jobs ORDER BY rowid").fetchall()

        print(phase, "busy", errors, "held", round(release - start, 3), "drain", round(time.monotonic() - release, 3),
              "cancelled", cancelled, "error", failure, "calls", calls, "rows", rows())
        before = rows()
        await asyncio.wait_for(Worker(tmp_path, Executor()).run_until_idle(), 8)
        print("restarted", phase, "rows", rows(), "calls", calls)
        assert failure is None and not cancelled
        assert rows() == before and len(calls) == len(set(calls)) == 2
        assert [row[1] for row in rows()] == ["ready", "failed" if phase == "fail" else "ready"]
        ideas = (await api.view("generation", key))["ideas"]
        assert [i["revision"] for i in ideas] == [1, 0 if phase == "fail" else 1]
        if phase == "fail":
            assert ideas[1]["error"] == "Отказ второй позиции"

    with closing(sqlite3.connect(tmp_path / "requests.sqlite")) as writer:
        asyncio.run(scenario(writer))


def test_worker_wait_can_be_cancelled_and_web_still_has_a_limit(tmp_path, monkeypatch):
    """Keep shutdown possible without making web requests wait forever."""
    upgrade(tmp_path)
    monkeypatch.setattr(repository, "BUSY_TIMEOUT", 0.01)
    monkeypatch.setattr(repository, "BUSY_ATTEMPTS", 1)
    classify = repository._busy
    seen = threading.Event()

    def observe(error):
        if classify(error):
            seen.set()
            return True
        return False

    monkeypatch.setattr(repository, "_busy", observe)

    async def scenario(writer):
        writer.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            await asyncio.wait_for(SQLite(tmp_path).run(lambda r: r.receipt_add("web", "one")), 2)
        seen.clear()
        task = asyncio.create_task(Worker(tmp_path, None).run_until_idle())
        assert await asyncio.to_thread(seen.wait, 3)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        writer.rollback()
        await asyncio.wait_for(Worker(tmp_path, None).run_until_idle(), 3)
        assert not writer.execute("SELECT id FROM wb_commands").fetchall()

    with closing(sqlite3.connect(tmp_path / "requests.sqlite")) as writer:
        asyncio.run(scenario(writer))


def test_busy_after_commit_is_not_replayed(tmp_path, monkeypatch):
    """Simulate an uncertain acknowledgement after a real commit."""
    upgrade(tmp_path)
    connect = sqlite3.connect
    commits = []

    class LostAck(sqlite3.Connection):
        def commit(self):
            super().commit()
            commits.append(True)
            error = sqlite3.OperationalError("uncertain commit")
            error.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise error

    monkeypatch.setattr(repository.sqlite3, "connect", lambda *a, **kw: connect(*a, **kw, factory=LostAck))
    tx = Worker(tmp_path, None).queue.tx
    with pytest.raises(sqlite3.OperationalError, match="uncertain commit"):
        asyncio.run(asyncio.wait_for(tx.run(lambda r: r.receipt_add("key", "intent")), 3))
    assert len(commits) == 1
    with closing(connect(tmp_path / "requests.sqlite")) as db:
        assert db.execute("SELECT * FROM wb_commands").fetchall() == [("key", "intent")]


def test_worker_rolls_back_busy_commit_before_repeating_write(tmp_path, monkeypatch):
    """Block COMMIT rather than BEGIN and verify only one write becomes visible."""
    upgrade(tmp_path)
    calls = []
    classify = repository._busy
    seen = threading.Event()
    monkeypatch.setattr(repository, "BUSY_TIMEOUT", 0.02)

    def observe(error):
        if classify(error):
            seen.set()
            return True
        return False

    def update(repo):
        repo.receipt_add("job", "once")
        calls.append(True)

    monkeypatch.setattr(repository, "_busy", observe)

    async def scenario(reader):
        assert reader.execute("PRAGMA journal_mode=DELETE").fetchone() == ("delete",)
        reader.execute("BEGIN")
        assert reader.execute("SELECT * FROM wb_commands").fetchall() == []
        tx = Worker(tmp_path, None).queue.tx
        task = asyncio.create_task(tx.run(update))
        try:
            assert await asyncio.to_thread(seen.wait, 3)
            assert calls and reader.execute("SELECT * FROM wb_commands").fetchall() == []
        finally:
            reader.rollback()
        await asyncio.wait_for(task, 3)
        assert len(calls) >= 2
        assert reader.execute("SELECT * FROM wb_commands").fetchall() == [("job", "once")]

    with closing(sqlite3.connect(tmp_path / "requests.sqlite")) as reader:
        asyncio.run(scenario(reader))


def test_shutdown_while_all_text_outputs_are_waiting(tmp_path, monkeypatch):
    """Release ownership before the other writer exits, then require manual retry."""
    upgrade(tmp_path)
    classify = repository._busy
    seen = threading.Event()

    def observe(error):
        if classify(error):
            seen.set()
            return True
        return False

    monkeypatch.setattr(repository, "_busy", observe)

    async def scenario(writer):
        api = Workbench(SQLite(tmp_path), None)
        key = str(uuid4())
        await api.create(key, "video", "Десять позиций", [])
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []

        class Executor:
            async def execute(self, job):
                calls.append(job["id"])
                if len(calls) == 10:
                    entered.set()
                await release.wait()
                return {"session_id": job["id"], "title": "Сцена", "description": "Сценарий", "steps": ["Кадр"]}

        task = asyncio.create_task(Worker(tmp_path, Executor()).run_until_idle())
        try:
            await asyncio.wait_for(entered.wait(), 8)
            writer.execute("BEGIN IMMEDIATE")
            release.set()
            assert await asyncio.to_thread(seen.wait, 5)
            start = time.monotonic()
            task.cancel()
            done, _ = await asyncio.wait([task], timeout=20)
            assert done and task.cancelled()
            print("shutdown during lock", time.monotonic() - start, "writer still active", writer.in_transaction)
            assert writer.in_transaction
        finally:
            writer.rollback()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await asyncio.wait_for(Worker(tmp_path, Executor()).run_until_idle(), 5)
        assert len(calls) == len(set(calls)) == 10
        ideas = (await api.view("generation", key))["ideas"]
        assert len(ideas) == 10 and all(i["status"] == "failed" and not i["revision"] for i in ideas)

    with closing(sqlite3.connect(tmp_path / "requests.sqlite")) as writer:
        asyncio.run(scenario(writer))
