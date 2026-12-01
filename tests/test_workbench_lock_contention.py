"""Verify durable completion and read-only empty polls under real SQLite contention."""

import asyncio
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextlib import closing
from uuid import uuid4

import pytest

from workbench.application.jobs import JobQueue
from workbench.application.services import Workbench
from workbench.infrastructure import readiness, repository
from workbench.infrastructure.repository import SQLite
from workbench.migrate import upgrade
from workbench.worker import Worker


def observe_busy(monkeypatch):
    """Signal the first actual SQLite contention error without injecting errors."""
    seen = threading.Event()
    classify = repository._busy

    def observe(error):
        busy = classify(error)
        if busy:
            seen.set()
        return busy

    monkeypatch.setattr(repository, "BUSY_TIMEOUT", 0.05)
    monkeypatch.setattr(repository, "_busy", observe)
    return seen


def test_ten_completions_behind_an_external_writer_do_not_repeat_execution(tmp_path, monkeypatch):
    upgrade(tmp_path)
    busy = observe_busy(monkeypatch)

    async def scenario():
        api = Workbench(SQLite(tmp_path), objects=None)
        key = str(uuid4())
        await api.create(key, "carousel", "Десять независимых идей", [])
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []

        class Executor:
            async def execute(self, job):
                calls.append(job["id"])
                if len(calls) == 10:
                    entered.set()
                await release.wait()
                return {"session_id": job["id"], "title": f"Идея {job["slot"]}", "description": "Сценарий",
                        "steps": ["Обложка"]}

        drain = asyncio.create_task(Worker(tmp_path, Executor()).run_until_idle())
        try:
            await asyncio.wait_for(entered.wait(), 5)
            with closing(sqlite3.connect(tmp_path / "requests.sqlite")) as external:
                external.execute("BEGIN IMMEDIATE")
                # Another adapter can poll an empty queue while the writer is occupied.
                assert await JobQueue(SQLite(tmp_path)).claim(("creative", "chat")) is None
                assert not busy.is_set()
                release.set()
                assert await asyncio.to_thread(busy.wait, 3)
                assert all(i["status"] == "running" for i in (await api.view("generation", key))["ideas"])
                external.rollback()
            await asyncio.wait_for(drain, 5)
        finally:
            if not drain.done():
                drain.cancel()
                await asyncio.gather(drain, return_exceptions=True)
        assert len(calls) == len(set(calls)) == 10
        ideas = (await api.view("generation", key))["ideas"]
        assert len(ideas) == 10 and all(i["status"] == "ready" and i["revision"] == 1 for i in ideas)

    asyncio.run(scenario())


def test_busy_commit_rolls_back_before_retry(tmp_path, monkeypatch):
    busy = observe_busy(monkeypatch)
    store = SQLite(tmp_path)

    async def scenario():
        with closing(sqlite3.connect(store.path)) as reader:
            # A reader in rollback-journal mode permits BEGIN IMMEDIATE and the
            # INSERT, but prevents the writer from committing its changes.
            reader.execute("PRAGMA journal_mode=DELETE")
            reader.execute("CREATE TABLE wb_commands(id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL)")
            reader.execute("BEGIN")
            reader.execute("SELECT COUNT(*) FROM wb_commands").fetchone()
            task = asyncio.create_task(store.run(lambda r: r.receipt_add("once", "same")))
            try:
                assert await asyncio.to_thread(busy.wait, 3)
            finally:
                reader.rollback()
            await asyncio.wait_for(task, 5)
            assert reader.execute("SELECT * FROM wb_commands").fetchall() == [("once", "same")]

    asyncio.run(scenario())


def test_two_event_loops_share_writer_admission_but_only_for_the_same_store(tmp_path, monkeypatch):
    busy = observe_busy(monkeypatch)
    monkeypatch.setattr(repository, "BUSY_ATTEMPTS", 1)
    other_store = tmp_path / "independent"
    other_store.mkdir()
    first, second, independent = SQLite(tmp_path), SQLite(tmp_path), SQLite(other_store)
    for store in (first, independent):
        with closing(sqlite3.connect(store.path)) as db:
            db.execute("CREATE TABLE wb_commands(id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL)")

    held, competing, release = threading.Event(), threading.Event(), threading.Event()

    def hold(repo):
        repo.receipt_add("first", "one")
        held.set()
        assert release.wait(5)

    def compete():
        competing.set()
        asyncio.run(second.run(lambda r: r.receipt_add("second", "two")))

    with ThreadPoolExecutor(max_workers=2) as loops:
        owner = loops.submit(asyncio.run, first.run(hold))
        try:
            assert held.wait(3)
            waiter = loops.submit(compete)
            assert competing.wait(3)
            # One DB has no remaining SQLite retry budget. Its writer must
            # wait above SQLite, while another DB is still free to commit.
            with pytest.raises(FutureTimeout):
                waiter.result(timeout=0.15)
            asyncio.run(independent.run(lambda r: r.receipt_add("other", "three")))
        finally:
            release.set()
        owner.result(timeout=3)
        waiter.result(timeout=3)
    assert not busy.is_set()
    assert asyncio.run(first.run(lambda r: r.receipt("second"), write=False)) == "two"


def test_readiness_monitor_lifetime_is_limited_to_the_production_worker(tmp_path, monkeypatch):
    upgrade(tmp_path)

    async def scenario():
        started, stopped = asyncio.Event(), asyncio.Event()

        async def monitor(store):
            assert store == tmp_path
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        monkeypatch.setattr(readiness, "monitor", monitor)
        worker = Worker(tmp_path, executor=None)
        async with worker.background():
            await asyncio.sleep(0)
            assert not started.is_set()
        production = asyncio.create_task(worker.run_forever())
        try:
            await asyncio.wait_for(started.wait(), 3)
        finally:
            production.cancel()
            with pytest.raises(asyncio.CancelledError):
                await production
        assert stopped.is_set()

    asyncio.run(scenario())
