"""Verify publication and manual retries at the HTTP/object-store boundary."""

import hashlib
import json
import sqlite3
from contextlib import asynccontextmanager, closing
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from PIL import Image

from workbench.infrastructure import drafts, executor
from workbench.infrastructure.objects import MinioObjects
from workbench_harness import API, Studio, command, download, get, message, ready_ideas, slide, uid, wait_for


class Bucket:
    """Keep MinIO protocol faults below the real object adapter."""

    def __init__(self):
        self.data = {}
        self.stats = {}
        self.fault = ""

    def bucket_exists(self, name):
        return True

    def put_object(self, bucket, key, stream, size, metadata):
        data = stream.read()
        assert len(data) == size and metadata["sha256"] == hashlib.sha256(data).hexdigest()
        if self.fault == "publish" and "/source/" in key:
            raise OSError("source PUT")
        if self.fault == "wrong_bytes" and "/files/1/" in key:
            data = bytes([data[0] ^ 1]) + data[1:]
        self.data[key] = data
        self.stats[key] = SimpleNamespace(size=size, metadata={"x-amz-meta-sha256": metadata["sha256"]})

    def stat_object(self, bucket, key):
        return self.stats[key]

    def get_object(self, bucket, key):
        if self.fault == "restore":
            raise OSError("GET")
        data = self.data[key]
        if self.fault == "truncate":
            data = data[:-1]
        return SimpleNamespace(stream=lambda size: [data], close=lambda: None, release_conn=lambda: None)


@pytest.fixture
def bench(tmp_path, monkeypatch):
    """Run real creative and chat jobs with offline author and PNG fixtures."""
    studio = Studio(tmp_path)
    bucket = Bucket()
    studio.objects = MinioObjects(bucket, "test")
    runner = executor.PiExecutor(studio.objects, tmp_path / "attempts")
    author = studio.executor.execute
    calls = []

    async def execute(job):
        if job["kind"] == "idea":
            return await author(job)
        return await runner.execute(job)

    @asynccontextmanager
    async def session(**options):
        work = options["work_dir"]
        session_id = uid()

        async def ask(prompt):
            context = json.loads((work / "brief.json").read_text())
            calls.append((session_id, context["note"]))
            if "previous_version" not in context:
                (work / "source/index.html").write_text(f"<main>{session_id}</main>")
            return json.dumps({"title": "Версия", "description": session_id, "times": [0.2, 1.2]})

        yield SimpleNamespace(session_id=session_id, ask=ask)

    def render(source, ready, times):
        for i, color in enumerate(("navy", "teal"), 1):
            (ready / f"{i:02}.png").write_bytes(slide(color))

    monkeypatch.setattr(studio.executor, "execute", execute)
    monkeypatch.setattr(executor, "export", render)
    monkeypatch.setattr(executor, "open_pi_session", session)
    return studio, bucket, calls


def create(client, count=2):
    key = command(client, "/generations", {"id": uid(), "idea_count": 1, "mode": "carousel", "text": "Карусель"})
    idea = ready_ideas(client, key)[0]["id"]
    command(client, f"/ideas/{idea}/batches", {"id": uid(), "creative_count": count})
    state = wait_for(client, f"/ideas/{idea}", lambda s: all(
        row["status"] in {"ready", "failed"} for row in s["batches"][0]["creatives"]
    ))
    return [f"/creatives/{row["id"]}" for row in state["batches"][0]["creatives"]]


def check_package(client, version):
    data = download(client, version["id"], "Материалы.zip")
    with ZipFile(BytesIO(data)) as package:
        assert package.namelist() == ["01.png", "02.png", "Подпись.txt"]
        assert package.read("Подпись.txt").decode() == version["description"]
        for name, color in [("01.png", (0, 0, 128)), ("02.png", (0, 128, 128))]:
            payload = download(client, version["id"], name)
            assert payload == package.read(name)
            with Image.open(BytesIO(payload)) as image:
                assert image.getpixel((1, 1)) == color
    return data


@pytest.mark.parametrize("restore_failures", [0, 1, 2])
def test_retry_preserves_finished_export_across_failed_base_reads(bench, restore_failures):
    """Do not pay for a second edit because a previous retry could not read its base."""
    studio, bucket, calls = bench
    with studio.open() as client:
        path, sibling = create(client)
        original, = get(client, path)["versions"]
        other, = get(client, sibling)["versions"]
        before = check_package(client, original)
        neighbor = check_package(client, other)
        bucket.fault = "publish"
        message(client, path.split("/")[-1], "Поменяй подпись")
        failed = wait_for(client, path, lambda s: s["status"] == "failed")
        assert failed["versions"] == [original] and len(calls) == 3
        confirmed = calls[-1][0]
        for _ in range(restore_failures):
            bucket.fault = "restore"
            command(client, path + "/retry", {"id": uid()})
            state = wait_for(client, path, lambda s: s["status"] == "failed")
            assert state["versions"] == [original] and len(calls) == 3
    bucket.fault = ""
    with studio.open() as client:
        token = {"id": uid()}
        command(client, path + "/retry", token)
        command(client, path + "/retry", token)
        state = wait_for(client, path, lambda s: s["status"] in {"ready", "failed"})
        with closing(sqlite3.connect(studio.store / "requests.sqlite")) as db:
            print("jobs", db.execute("SELECT id,kind,status FROM wb_jobs ORDER BY rowid").fetchall())
        receipts = sorted([json.loads(f.read_text()) for f in (studio.store.parent / "attempts/audit").glob("*.json")],
                          key=lambda r: r["started"])
        print("attempts", [(r["id"], r["phase"], r["outcome"], r.get("session_id"),
                            r["turns_started"], r.get("restored_from")) for r in receipts])
        assert state["status"] == "ready" and len(state["versions"]) == 2, state
        edited = next(v for v in state["versions"] if v["id"] == state["current_id"])
        assert edited["parent_id"] == original["id"]
        assert check_package(client, edited) != before
        assert check_package(client, original) == before and check_package(client, other) == neighbor
        assert len(calls) == 3 and edited["description"] == confirmed, calls


def test_partial_download_is_not_served(bench):
    studio, bucket, calls = bench
    with studio.open() as client:
        path, = create(client, 1)
        version, = get(client, path)["versions"]
        name = "Материалы.zip"
        expected = download(client, version["id"], name)
        bucket.fault = "truncate"
        response = client.get(f"{API}/versions/{version["id"]}/files/{name}")
        assert response.status_code == 503 and response.content[:2] != b"PK"
        bucket.fault = ""
        assert download(client, version["id"], name) == expected and len(calls) == 1


def test_corrupt_upload_with_matching_metadata_is_not_ready(bench):
    studio, bucket, calls = bench
    bucket.fault = "wrong_bytes"
    with studio.open() as client:
        path, = create(client, 1)
        state = get(client, path)
        if state["versions"]:
            version, = state["versions"]
            res = client.get(f"{API}/versions/{version["id"]}/files/01.png")
            print("GET", res.status_code, "status", state["status"])
        assert state["status"] == "failed" and not state["versions"]
        bucket.fault = ""
        command(client, path + "/retry", {"id": uid()})
        state = wait_for(client, path, lambda s: s["status"] in {"ready", "failed"})
        version, = state["versions"]
        assert state["status"] == "ready" and len(calls) == 1
        assert version["description"] == calls[0][0]
        check_package(client, version)


def test_retry_chain_rejects_foreign_or_cyclic_links(tmp_path):
    """A failed restore must not authorize another creative or partial staging data."""
    first, middle, last = uid(), uid(), uid()
    job = {"id": last, "retry_attempt_id": last, "retry_parent": middle, "creative_id": uid()}
    stage = tmp_path / "incomplete"
    (stage / "work/source").mkdir(parents=True)
    (stage / "work/source/index.html").write_text("partial")
    original = tmp_path / "drafts" / first
    original.mkdir(parents=True)
    receipt = {"id": middle, "phase": "restore", "draft_binding": drafts.binding(job), "retry_parent": first}
    assert drafts.save(tmp_path, stage, receipt)
    assert [path.name for path in (original.parent / middle).iterdir()] == ["manifest.json"]
    manifest = original / "manifest.json"
    link = {"job": first, "binding": drafts.binding(job), "restore_parent": middle}
    manifest.write_text(json.dumps({**link, "binding": drafts.binding({**job, "creative_id": uid()})}))
    with pytest.raises(ValueError, match="другой версии"):
        drafts.restore(tmp_path, stage, job)
    manifest.write_text(json.dumps(link))
    with pytest.raises(ValueError, match="цепочка"):
        drafts.restore(tmp_path, stage, job)
