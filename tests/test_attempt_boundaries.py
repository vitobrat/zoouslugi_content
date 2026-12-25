"""Verify storyboard admission, portable image candidates, and crash cleanup."""

import asyncio
import json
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


def _crash_after_creative_files(root, job):
    from contextlib import asynccontextmanager
    from types import SimpleNamespace

    from PIL import Image
    from workbench.infrastructure import executor

    @asynccontextmanager
    async def session(**options):
        async def ask(prompt):
            work = options["work_dir"]
            (work / "source/index.html").write_text("unfinished")
            private = work.parent / "generated"
            private.mkdir()
            Image.new("RGB", (4, 4), "green").save(private / f"pi-image-{job['id']}.png")
            os._exit(81)

        yield SimpleNamespace(session_id=str(uuid4()), ask=ask)

    executor.open_pi_session = session
    asyncio.run(PiExecutor(None, root).execute(job))


def test_abrupt_exit_keeps_draft_for_its_manual_retry_only(tmp_path):
    from PIL import Image
    from workbench.infrastructure import drafts

    root = tmp_path / "attempts"
    job = {"id": str(uuid4()), "creative_id": str(uuid4()), "kind": "creative", "slot": 1,
           "mode": "video", "text": "test", "attachments": []}
    child = multiprocessing.get_context("spawn").Process(target=_crash_after_creative_files, args=(root, job))
    child.start()
    child.join(30)
    if child.is_alive():
        child.kill()
        child.join()
    assert child.exitcode == 81
    PiExecutor(None, root).clean_orphaned_attempts()
    assert not list(root.glob("pi-work-*"))
    stage = tmp_path / "next"
    (stage / "work/source").mkdir(parents=True)
    key = str(uuid4())
    retry = {**job, "id": key, "retry_parent": job["id"]}
    assert drafts.restore(root, stage, retry) is None
    retry["retry_attempt_id"] = key
    assert drafts.restore(root, stage, retry)["phase"] == "pi"
    assert (stage / "work/source/index.html").read_text() == "unfinished"
    with Image.open(stage / "work/images" / f"pi-image-{job['id']}.png") as image:
        assert image.getpixel((0, 0)) == (0, 128, 0)


def test_late_image_is_bound_to_the_sealed_draft_and_restored_only_on_retry(tmp_path):
    from PIL import Image
    from workbench.infrastructure import drafts
    from workbench.infrastructure.pi_archive import digest

    parent, key, session = (str(uuid4()) for _ in range(3))
    job = {"id": key, "retry_attempt_id": key, "retry_parent": parent, "creative_id": str(uuid4())}
    old = tmp_path / "old"
    (old / "work/source").mkdir(parents=True)
    (old / "work/source/index.html").write_text("draft")
    (old / "images.jsonl").write_text("")
    assert drafts.save(tmp_path, old, {"id": parent, "draft_binding": drafts.binding(job),
                                      "phase": "pi", "session_id": session})
    folder = tmp_path / "drafts" / parent
    sealed = {f.name: digest(f) for f in folder.iterdir()}
    extra = tmp_path / "recovered-images" / parent
    extra.mkdir(parents=True)
    name = f"pi-image-{uuid4()}.png"
    Image.new("RGB", (4, 4), "orange").save(extra / name)
    receipt = {"name": name, "thread": str(uuid4()), "digest": digest(extra / name), "request": "c" * 64,
               "job": parent, "session": session, "manifest_sha256": sealed["manifest.json"]}
    (extra / "receipt.json").write_text(json.dumps(receipt))

    def restore(path):
        (path / "work/source").mkdir(parents=True)
        return drafts.restore(tmp_path, path, job)

    stage = tmp_path / "retry"
    assert restore(stage)["recovered_image"] == name
    assert digest(stage / "generated" / name) == digest(stage / "work/images" / name) == receipt["digest"]
    assert json.loads((stage / "images.jsonl").read_text())["thread"] == receipt["thread"]
    (extra / name).write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="целостность"):
        restore(tmp_path / "invalid")
    (extra / "receipt.json").write_text(json.dumps({**receipt, "session": str(uuid4())}))
    with pytest.raises(ValueError, match="другому черновику"):
        restore(tmp_path / "foreign")
    assert {f.name: digest(f) for f in folder.iterdir()} == sealed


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
