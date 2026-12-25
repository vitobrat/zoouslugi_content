"""Verify durable version and chat boundaries across abrupt process exits."""

import asyncio
import multiprocessing
import os
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from main import create_app
from workbench.application.jobs import JobQueue
from workbench.infrastructure.repository import SQLiteRepository
from workbench.worker import Worker
from workbench_harness import ORIGIN, Studio, command, download, get, message, uid


def _crash_worker(root, cut):
    """Exit during a real SQLite transaction or immediately after its commit."""
    studio = Studio(root)
    original_add = SQLiteRepository.version_add
    original_finish = SQLiteRepository.finish
    original_completed = JobQueue.completed
    execute = studio.executor.execute

    def add(repo, version):
        original_add(repo, version)
        if cut == "insert":
            os._exit(81)

    def finish(repo, key, status, error, session):
        original_finish(repo, key, status, error, session)
        if cut == "before_commit":
            os._exit(82)

    async def completed(queue, key, result):
        await original_completed(queue, key, result)
        if cut == "after_commit":
            os._exit(83)

    async def record(job):
        with (root / "calls").open("a") as log:
            print(job["id"], file=log)
        return await execute(job)

    SQLiteRepository.version_add = add
    SQLiteRepository.finish = finish
    JobQueue.completed = completed
    studio.executor.execute = record
    asyncio.run(Worker(studio.store, studio.executor).run_until_idle())


@pytest.mark.parametrize(("cut", "code"), [("insert", 81), ("before_commit", 82), ("after_commit", 83)])
def test_original_and_first_buffered_turn_commit_together(tmp_path, cut, code):
    """Require one original and one addressed edit despite a process death."""
    studio = Studio(tmp_path)
    web = create_app(store=studio.store, objects=studio.objects, author=studio)

    def drain():
        asyncio.run(asyncio.wait_for(Worker(studio.store, studio.executor).run_until_idle(), 8))

    with TestClient(web, base_url=ORIGIN) as client:
        generation = command(client, "/generations", {
            "id": uid(), "mode": "carousel", "text": "Проверка очереди", "idea_count": 1,
        })
        drain()
        idea = get(client, f"/generations/{generation}")["ideas"][0]["id"]
        command(client, f"/ideas/{idea}/batches", {"id": uid(), "note": "Синий фон", "creative_count": 1})
        creative, = get(client, f"/ideas/{idea}")["batches"][0]["creatives"]
        cid = creative["id"]
        path = f"/creatives/{cid}"
        edit = message(client, cid, "Зелёный фон")
        question = message(client, cid, "Какой фон?")
        child = multiprocessing.get_context("spawn").Process(target=_crash_worker, args=(tmp_path, cut))
        child.start()
        child.join(20)
        if child.is_alive():
            child.kill()
            child.join()
        assert child.exitcode == code
        job, = (tmp_path / "calls").read_text().splitlines()
        committed = cut == "after_commit"
        with closing(sqlite3.connect(studio.store / "requests.sqlite")) as db:
            assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
            assert db.execute("PRAGMA foreign_key_check").fetchall() == []
            jobs = db.execute("SELECT id,kind,status FROM wb_jobs ORDER BY rowid").fetchall()
            assert jobs[1] == (job, "creative", "ready" if committed else "running")
            assert [r[1:] for r in jobs[2:]] == ([("chat", "queued")] if committed else [])
            print(cut, "at crash", jobs)
        assert len(get(client, path)["versions"]) == int(committed)
        drain()
        if not committed:
            state = get(client, path)
            assert state["status"] == "failed" and "неизвестен" in state["error"]
            assert not state["versions"] and not studio.executor.calls_of("creative")
            assert [m["status"] for m in state["messages"]] == ["queued", "queued"]
            retry = {"id": uid()}
            command(client, path + "/retry", retry)
            drain()
            command(client, path + "/retry", retry)
            assert studio.executor.calls_of("creative")[0].job["retry_parent"] == job
        state = get(client, path)
        original, edited = state["versions"]
        assert original["id"] == edited["parent_id"] == state["original_id"]
        assert edited["id"] == state["current_id"]
        assert "Зелёный фон" not in original["description"] and "Зелёный фон" in edited["description"]
        assert [m["id"] for m in state["messages"] if m["role"] == "user"] == [edit, question]
        assert all(m["status"] == "ready" for m in state["messages"])
        for version in state["versions"]:
            assert download(client, version["id"], "Подпись.txt").decode() == version["description"]
        drain()
        assert get(client, path) == state
        calls = [c.job["id"] for c in studio.executor.calls]
        print(cut, "restart calls", calls[1:])
        assert len(set(calls)) == len(calls) == (3 if committed else 4) and job not in calls
