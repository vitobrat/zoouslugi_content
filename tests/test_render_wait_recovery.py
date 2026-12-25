"""Recover a confirmed composition after interruption before render admission."""

import asyncio
import json
import multiprocessing
import os
import threading
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from PIL import Image

from pi_runtime import render_slots
from workbench.infrastructure import executor
from workbench_harness import Objects


def _session_factory(root, *, incomplete=False):
    @asynccontextmanager
    async def session(**options):
        session_id = str(uuid4())

        async def ask(prompt):
            with (root / "sessions").open("a") as out:
                print(session_id, file=out)
            markup = "<img src=missing.png>" if incomplete else f"<main>{session_id}</main>"
            (options["work_dir"] / "source/index.html").write_text(markup)
            return json.dumps({"title": "Сцена", "description": session_id, "times": [0.5]})

        yield SimpleNamespace(session_id=session_id, ask=ask)

    return session


def _observe_contention(patch, callback):
    flock = render_slots.fcntl.flock

    def observe(fd, operation):
        try:
            return flock(fd, operation)
        except BlockingIOError:
            callback()
            raise

    patch.setattr(render_slots.fcntl, "flock", observe)


def _crash_at_wait(root, job):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(render_slots, "_LOCK_ROOT", root / "locks")
        patch.setattr(executor, "open_pi_session", _session_factory(root))
        _observe_contention(patch, lambda: os._exit(79))
        asyncio.run(executor.PiExecutor(None, root / "attempts").execute(job))


@pytest.fixture
def render_case(tmp_path, monkeypatch):
    """Provide one real export slot with an offline image producer."""
    monkeypatch.setenv("PI_RENDER_SLOTS", "1")
    monkeypatch.setattr(render_slots, "_LOCK_ROOT", tmp_path / "locks")
    monkeypatch.setattr(executor, "open_pi_session", _session_factory(tmp_path))
    job = {"id": str(uuid4()), "creative_id": str(uuid4()), "kind": "creative", "slot": 1,
           "mode": "carousel", "text": "Первая сцена", "attachments": [], "note": "",
           "idea": {"title": "Сцена", "description": "Сценарий", "steps": ["Кадр"]}}
    root = tmp_path / "attempts"
    runner = executor.PiExecutor(Objects(tmp_path / "objects"), root)
    rendered = []

    def export(source, output, times):
        rendered.append((source / "index.html").read_text())
        Image.new("RGB", (4, 4), "blue").save(output / "01.png")

    monkeypatch.setattr(executor, "export", export)
    return job, root, runner, rendered


def _retry(job):
    new = str(uuid4())
    return dict(job, id=new, retry_attempt_id=new, retry_parent=job["id"], retry_diagnostic="Остановка")


@pytest.mark.parametrize("crash", [False, True])
def test_confirmed_render_wait_resumes_without_another_author(tmp_path, monkeypatch, render_case, crash):
    """Require the same session and ready bytes after a manual retry."""
    job, root, runner, rendered = render_case

    async def stop():
        waiting = threading.Event()
        _observe_contention(monkeypatch, waiting.set)
        with render_slots.render_slot():
            attempt = asyncio.create_task(runner.execute(job))
            assert await asyncio.to_thread(waiting.wait, 5)
            attempt.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(attempt, 5)

    if crash:
        with render_slots.render_slot():
            child = multiprocessing.get_context("spawn").Process(target=_crash_at_wait, args=(tmp_path, job))
            child.start()
            child.join(15)
            if child.is_alive():
                child.kill()
                child.join()
            assert child.exitcode == 79
        runner.clean_orphaned_attempts()
    else:
        asyncio.run(stop())
    assert not list(root.glob("pi-work-*"))
    session = (tmp_path / "sessions").read_text().strip()
    retry = _retry(job)
    result = asyncio.run(runner.execute(retry))
    assert (tmp_path / "sessions").read_text().splitlines() == [session]
    assert result["session_id"] == result["description"] == session
    assert rendered[-1] == f"<main>{session}</main>"
    audit = json.loads(next((root / "audit").glob(f"{retry["id"]}-*.json")).read_text())
    assert audit["turns_started"] == 0 and audit["restored_from"] == job["id"]


def test_author_can_repair_after_recovered_export_rejects_source(tmp_path, monkeypatch, render_case):
    """A confirmed local source error must not trap future retries in export."""
    job, root, runner, rendered = render_case

    def unavailable(*args):
        raise OSError("Temporary storage failure")

    with monkeypatch.context() as patch:
        patch.setattr(executor, "open_pi_session", _session_factory(tmp_path, incomplete=True))
        patch.setattr(executor, "pack", unavailable)
        with pytest.raises(executor.PiAttemptError, match="Temporary storage failure"):
            asyncio.run(runner.execute(job))
    retry = _retry(job)
    with pytest.raises(executor.PiAttemptError, match="локальный ресурс"):
        asyncio.run(runner.execute(retry))
    assert len((tmp_path / "sessions").read_text().splitlines()) == 1 and not rendered
    result = asyncio.run(runner.execute(_retry(retry)))
    first, second = (tmp_path / "sessions").read_text().splitlines()
    assert first != second == result["session_id"] and rendered == [f"<main>{second}</main>"]
