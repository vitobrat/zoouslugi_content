"""Verify storyboard admission, portable image candidates, and crash cleanup."""

import asyncio
import multiprocessing
import os
from pathlib import Path
from uuid import uuid4

import pytest

from workbench.application.services import Workbench
from workbench.domain.model import Generation, Idea, Invalid
from workbench.infrastructure.executor import PiExecutor
from workbench.infrastructure.pi_archive import inventory, pack, unpack
from workbench.infrastructure.pi_dependencies import validate_dependencies
from workbench.infrastructure.repository import SQLite
from workbench.migrate import upgrade
from workbench.worker import Worker, worker_lock


@pytest.mark.parametrize(("mode", "limit"), [("carousel", 48), ("video", 100)])
def test_storyboard_admission(tmp_path, mode, limit):
    upgrade(tmp_path)
    tx = SQLite(tmp_path)
    bench = Workbench(tx, None)
    gid, iid = str(uuid4()), str(uuid4())
    valid = {"title": "Сценарий", "description": "Описание", "steps": ["Шаг"] * limit}
    oversized = {**valid, "steps": [*valid["steps"], "Лишний пункт"]}

    def historical(repo):
        repo.generation_add(Generation(gid, mode, "Бриф", []))
        repo.idea_add(gid, Idea(id=iid, slot=1, status="ready", revisions=[oversized]))

    async def verify():
        await tx.run(historical)
        with pytest.raises(Invalid):
            await bench.edit_idea(iid, oversized)
        with pytest.raises(Invalid):
            await bench.batch(str(uuid4()), iid, "", 1)
        assert await tx.run(lambda repo: repo.waiting(("creative",)), write=False) is None
        await bench.edit_idea(iid, valid)
        await bench.batch(str(uuid4()), iid, "", 2)
        state = await bench.view("idea", iid)
        assert state["steps"] == valid["steps"] and len(state["batches"][0]["creatives"]) == 4

    asyncio.run(verify())


@pytest.mark.parametrize("tag", ["img", "source"])
def test_srcset_requires_each_local_candidate(tmp_path, tag):
    index = tmp_path / "index.html"
    (tmp_path / "small.png").touch()
    index.write_text(f"""<picture><{tag} srcset="small.png 1x, large,wide.png 2x"></picture>""")
    with pytest.raises(ValueError, match="ресурс"):
        validate_dependencies(tmp_path)
    (tmp_path / "large,wide.png").touch()
    validate_dependencies(tmp_path)
    index.write_text(f"""<{tag} srcset="small.png 1x, data:image/png;base64,AAAA 2x">""")
    with pytest.raises(ValueError, match="data URI"):
        validate_dependencies(tmp_path)


def test_author_preview_cache_is_not_an_editable_asset(tmp_path):
    source = tmp_path / "source"
    cache = source / ".hyperframes/artifacts/checks"
    cache.mkdir(parents=True)
    (cache / "diagnostic.json").write_text("{}")
    (source / "index.html").write_text("<html>Проверено</html>")
    hashes = inventory(source)
    archive = tmp_path / "source.zip"
    pack(source, hashes, {"version": 1}, archive)
    restored = tmp_path / "restored"
    unpack(archive, restored)
    assert (restored / "source/index.html").read_bytes() == (source / "index.html").read_bytes()
    assert not (restored / "source/.hyperframes").exists()


def _crash_in_restore(store: Path, started) -> None:
    class InterruptedTransfer:
        def fetch(self, descriptor, destination):
            destination.write_bytes(b"partial private attachment")
            os._exit(79)

    job = {"id": str(uuid4()), "kind": "idea", "mode": "video", "slot": 1,
           "attachments": [{"name": "input.txt", "key": "original", "sha256": "0" * 64, "size": 1}]}
    with worker_lock(store):
        started.set()
        asyncio.run(PiExecutor(InterruptedTransfer(), store / "attempts").execute(job))


def test_worker_recovers_only_a_proven_real_attempt(tmp_path):
    upgrade(tmp_path)
    root = tmp_path / "attempts"
    context = multiprocessing.get_context("spawn")
    started = context.Event()
    child = context.Process(target=_crash_in_restore, args=(tmp_path, started))
    child.start()
    try:
        # A cold interpreter import on busy CI is not part of the transfer deadline.
        assert started.wait(timeout=60), "The crash fixture did not acquire the worker lock."
        child.join(timeout=15)
        assert child.exitcode == 79
    finally:
        if child.is_alive():
            child.kill()
            child.join()
    stage, = root.glob("pi-work-*")
    receipt, = (root / "audit").glob("*.json")
    before = receipt.read_bytes()
    foreign = root / (stage.name[:-8] + ("aaaaaaaa" if not stage.name.endswith("aaaaaaaa") else "bbbbbbbb"))
    foreign.mkdir()
    (foreign / ".pi-workspace").write_text(foreign.name)
    data = root / "requests.sqlite"
    data.write_bytes(b"untouched")
    link = root / (stage.name[:-8] + "cccccccc")
    link.symlink_to(foreign, target_is_directory=True)
    worker = Worker(tmp_path, PiExecutor(None, root))
    with worker_lock(tmp_path), pytest.raises(RuntimeError, match="исполнитель"):
        asyncio.run(worker.run_until_idle())
    assert stage.is_dir()
    asyncio.run(worker.run_until_idle())
    assert not stage.exists() and foreign.is_dir() and link.is_symlink()
    assert data.read_bytes() == b"untouched" and receipt.read_bytes() == before
