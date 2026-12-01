"""Verify the request lifecycle using real SQLite, file storage and HTTP."""

import asyncio
import time
from io import BytesIO
from threading import Event
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from creation.infrastructure.workspace import Workspace
from main import create_app

ORIGIN = "http://127.0.0.1"
HEADERS = {"Origin": ORIGIN, "X-Pi-UI": "1"}
REQUESTS = "/api/v1/requests"


def finished(client, key):
    """Wait for the observable terminal response."""
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        response = client.get(f"{REQUESTS}/{key}")
        assert response.status_code == 200
        job = response.json()
        if job["status"] != "running":
            return job
        time.sleep(0.02)
    pytest.fail("Content request did not settle.")


def test_original_uploads_idempotent_admission_and_archived_result(tmp_path):
    workspace = Workspace(tmp_path)
    release = Event()
    calls = []

    class Author:
        async def generate(self, request):
            folder = workspace.path(request.id)
            calls.append([(a.name, (folder / "inputs" / a.stored).read_bytes())
                          for a in request.brief.attachments])
            assert await asyncio.to_thread(release.wait, 4)
            output = folder / "output"
            (output / "Подпись.txt").write_text("Для специалистов", encoding="utf-8")
            (output / "private.txt").symlink_to(tmp_path / ".server.lock")
            (output / "not-for-download.html").write_text("<html></html>")
            return "Готово", workspace.collect(request.id)

    key = str(uuid4())
    body = {"id": key, "text": "Сопоставь два файла."}
    uploads = [("files", ("../Бриф.txt", b"first")), ("files", ("Бриф.txt", b"second"))]
    with TestClient(create_app(tmp_path, Author()), base_url=ORIGIN) as client:
        def send(parts):
            return client.post(f"{REQUESTS}/with-files", data=body, files=parts, headers=HEADERS)

        assert client.get(REQUESTS).json() == []
        assert client.post(REQUESTS, json=body).status_code == 403
        assert send(uploads).status_code == 202
        assert send(uploads).status_code == 202
        assert send([uploads[0], ("files", ("Бриф.txt", b"changed"))]).status_code == 409
        assert client.post(REQUESTS, json={**body, "id": str(uuid4())}, headers=HEADERS).status_code == 409
        release.set()
        result = finished(client, key)
        assert calls == [[("Бриф.txt", b"first"), ("Бриф.txt", b"second")]]
        assert result["status"] == "done" and result["answer"] == "Готово"
        assert result["caption"] == "Для специалистов"
        assert set(result["files"]) == {"Подпись.txt", "Материалы.zip"}
        prefix = f"{REQUESTS}/{key}/files/"
        assert client.get(prefix + "private.txt").status_code == 404
        with ZipFile(BytesIO(client.get(prefix + "Материалы.zip").content)) as archive:
            assert archive.read("Подпись.txt").decode() == result["caption"]
    with TestClient(create_app(tmp_path, Author()), base_url=ORIGIN) as client:
        assert client.get(REQUESTS).json()[0]["id"] == key
        assert client.get(f"{REQUESTS}/{key}").json()["answer"] == "Готово"
        assert len(calls) == 1


def test_restart_never_replays_an_interrupted_request(tmp_path):
    calls = []
    started = Event()

    class Interrupted:
        async def generate(self, request):
            calls.append(request.id)
            started.set()
            await asyncio.Event().wait()

    body = {"id": str(uuid4()), "text": "Подготовь пост."}
    with TestClient(create_app(tmp_path, Interrupted()), base_url=ORIGIN) as client:
        assert client.post(REQUESTS, json=body, headers=HEADERS).status_code == 202
        assert started.wait(3)
    with TestClient(create_app(tmp_path, Interrupted()), base_url=ORIGIN) as client:
        assert finished(client, body["id"])["status"] == "failed"
        assert client.post(REQUESTS, json=body, headers=HEADERS).json()["status"] == "failed"
    assert len(calls) == 1


@pytest.mark.parametrize("invalid_file", [False, True])
def test_video_requires_a_playable_output(tmp_path, invalid_file):
    workspace = Workspace(tmp_path)

    class Author:
        async def generate(self, request):
            if invalid_file:
                (workspace.path(request.id) / "output/Ролик.mp4").write_bytes(b"not video")
            return "Готово", workspace.collect(request.id)

    key = str(uuid4())
    with TestClient(create_app(tmp_path, Author()), base_url=ORIGIN) as client:
        response = client.post(REQUESTS, json={"id": key, "text": "Ролик", "mode": "video"}, headers=HEADERS)
        assert response.status_code == 202
        result = finished(client, key)
        assert result["status"] == "failed" and not result["files"]
        assert "MP4" in result["answer"]


def test_retry_after_crash_before_commit_never_adopts_stale_files(tmp_path):
    key = str(uuid4())
    old_output = tmp_path / key / "output"
    old_output.mkdir(parents=True)
    (old_output / "stale.txt").write_text("uncommitted")
    workspace = Workspace(tmp_path)

    class Author:
        async def generate(self, request):
            return "Свежий ответ", workspace.collect(request.id)

    with TestClient(create_app(tmp_path, Author()), base_url=ORIGIN) as client:
        response = client.post(REQUESTS, json={"id": key, "text": "Вопрос"}, headers=HEADERS)
        assert response.status_code == 202
        job = finished(client, key)
        assert job["status"] == "done" and job["files"] == []
        assert client.get(f"{REQUESTS}/{key}/files/stale.txt").status_code == 404
    assert next(tmp_path.glob(".uncommitted-*/output/stale.txt")).read_text() == "uncommitted"
