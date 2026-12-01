"""HTTP harness with durable object bytes and a controllable external executor."""

import asyncio
import copy
import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

from fastapi.testclient import TestClient
from PIL import Image

from main import create_app

ORIGIN = "http://127.0.0.1"
API = "/api/v1"
HEADERS = {"Origin": ORIGIN, "X-Pi-UI": "1"}
BRIEF = "Есть раздел специалистов и надо привлечь специалистов для животных, чтобы они регистрировались и находили клиентов себе"
WAIT = 10


def uid():
    return str(uuid4())


def archive(entries):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as stream:
        for name, data in entries.items():
            stream.writestr(name, data)
    return buffer.getvalue()


@lru_cache(maxsize=1)
def video_bytes():
    """Make a small seekable H.264 file without a renderer or model."""
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "clip.mp4"
        subprocess.run(
            [shutil.which("ffmpeg") or str(Path(__file__).resolve().parents[1]
                                           / "node_modules/@ffmpeg-installer/linux-x64/ffmpeg"),
             "-loglevel", "error", "-f", "lavfi", "-i", "color=s=32x32:r=4",
             "-t", "1", "-threads", "1", "-c:v", "libx264", "-movflags", "+faststart", str(path)],
            check=True, timeout=15,
        )
        return path.read_bytes()


def slide(color):
    buffer = BytesIO()
    Image.new("RGB", (4, 4), color).save(buffer, "PNG")
    return buffer.getvalue()


class Objects:
    """Implement the synchronous object port on an isolated directory."""

    def __init__(self, root):
        self.root = root
        self.reject_source = False
        self.rejected_keys = []

    def path(self, key):
        path = (self.root / key).resolve()
        assert path.is_relative_to(self.root.resolve()) and path != self.root
        return path

    def put(self, path, key, name):
        if self.reject_source and name == "source.zip":
            self.rejected_keys.append(key)
            raise OSError("Object storage unavailable during source upload")
        data = path.read_bytes()
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as handle:
            handle.write(data)
        Path(handle.name).replace(target)
        return {"name": name, "key": key, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    def fetch(self, descriptor, destination):
        data = self.path(descriptor["key"]).read_bytes()
        assert len(data) == descriptor["size"] and hashlib.sha256(data).hexdigest() == descriptor["sha256"]
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(data)


@dataclass
class Call:
    job: dict
    loop: asyncio.AbstractEventLoop
    gate: asyncio.Future

    def release(self, *, fail=False):
        def finish():
            if not self.gate.done():
                self.gate.set_result(fail)

        self.loop.call_soon_threadsafe(finish)


class Executor:
    """Block selected real worker calls without holding a thread per job."""

    def __init__(self, root, objects):
        self.root = root
        self.objects = objects
        self.hold = set()
        self.calls = []
        self.changed = threading.Condition()

    def calls_of(self, kind):
        with self.changed:
            return [call for call in self.calls if call.job["kind"] == kind]

    def barrier(self, kind, total):
        with self.changed:
            assert self.changed.wait_for(lambda: len(self.calls_of(kind)) >= total, WAIT), (
                f"Only {len(self.calls_of(kind))} of {total} {kind} jobs entered the executor"
            )
            return self.calls_of(kind)

    async def execute(self, job):
        loop = asyncio.get_running_loop()
        call = Call(copy.deepcopy(job), loop, loop.create_future())
        with self.changed:
            self.calls.append(call)
            held = job["kind"] in self.hold
            self.changed.notify_all()
        if held and await asyncio.wait_for(call.gate, WAIT * 3):
            raise RuntimeError("Injected external session failure")
        session_id = uid()
        if job["kind"] in {"idea", "revise_idea"}:
            title = f"Идея {job["slot"]}: {job["text"]}"
            if job["kind"] == "revise_idea":
                title = f"{job["idea"]["title"]}: {job["note"]}"
            steps = (["Карточка: лапа; текст: «Кто?»", "Карточка: след; текст: «Куда?»"]
                     if job["mode"] == "carousel" else ["2 с: собака бежит, слышен лай", "1 с: стоп-кадр, тишина"])
            return {"title": title, "description": f"Замысел {title}", "steps": steps, "session_id": session_id}
        if job["kind"] == "chat" and job["note"].endswith("?"):
            return {"reply": f"Ответ: {job["note"]}", "session_id": session_id}
        assert job["kind"] in {"creative", "chat"}
        return await asyncio.to_thread(self._material, job, session_id)

    def _material(self, job, session_id):
        folder = self.root / session_id
        folder.mkdir(parents=True)
        base = job.get("base")
        previous = []
        if job["kind"] == "chat":
            self.objects.fetch(base["source"], folder / "base.zip")
            with ZipFile(folder / "base.zip") as source:
                previous = json.loads(source.read("project.json"))
                assert source.read("assets/palette.txt") == b"brand"
        trace = [*previous, job["note"]]
        title = (job.get("idea") or base)["title"]
        caption = "\n".join([f"{session_id}: {title}", f"Вариант {job["slot"]}", *filter(None, trace)])
        if job["mode"] == "carousel":
            entries = {"01.png": slide("navy"), "02.png": slide("teal"), "Подпись.txt": caption.encode()}
            entries["Материалы.zip"] = archive(entries)
        else:
            entries = {"Ролик.mp4": video_bytes(), "Описание.txt": caption.encode()}

        def upload(name, data):
            path = folder / name
            path.write_bytes(data)
            return self.objects.put(path, f"private/{session_id}/{name}", name)

        return {
            "title": f"Исполнение {job["slot"]}", "description": caption, "session_id": session_id,
            "files": [upload(name, data) for name, data in entries.items()],
            "source": upload("source.zip", archive({"project.json": json.dumps(trace), "assets/palette.txt": b"brand"})),
        }


class Studio:
    """Start a fresh application lifespan and event loop on the same store."""

    def __init__(self, root):
        self.store = root / "store"
        self.objects = Objects(root / "objects")
        self.executor = Executor(root / "attempts", self.objects)
        self.legacy_calls = []

    async def generate(self, request):
        """Trap accidental dispatch through the legacy author port."""
        self.legacy_calls.append(request.id)
        raise AssertionError("Unexpected legacy author call")

    @contextmanager
    def open(self):
        app = create_app(store=self.store, author=self, executor=self.executor, objects=self.objects)
        with TestClient(app, base_url=ORIGIN) as client:
            yield client


def get(client, path):
    response = client.get(API + path)
    assert response.status_code == 200, response.text
    return response.json()


def wait_for(client, path, predicate):
    """Wait for a public persisted state, not for the fake to return."""
    deadline = time.monotonic() + WAIT
    while True:
        state = get(client, path)
        if predicate(state):
            return state
        assert time.monotonic() < deadline, f"Timeout reading {path}: {state}"
        time.sleep(0.02)


def command(client, path, body=None, *, method="POST"):
    response = client.request(method, API + path, json=body, headers=HEADERS)
    assert response.is_success, (path, response.text)
    payload = response.json()
    assert set(payload) == {"id"} and str(UUID(payload["id"])) == payload["id"]
    return payload["id"]


def generation(client, *, mode="carousel", text=BRIEF):
    key = uid()
    assert command(client, "/generations", {"id": key, "text": text, "mode": mode}) == key
    return key


def ready_ideas(client, key):
    return wait_for(client, f"/generations/{key}", lambda g: g["status"] == "ready")["ideas"]


def batch(client, idea, note=""):
    key = uid()
    assert command(client, f"/ideas/{idea}/batches", {"id": key, "note": note}) == key
    return key


def creatives(client, idea, key, *, ready=False):
    def match(state):
        return next((b["creatives"] for b in state["batches"] if b["id"] == key), [])

    path = f"/ideas/{idea}"
    state = wait_for(client, path, lambda s: len(match(s)) == 4 and (
        not ready or all(c["status"] == "ready" for c in match(s))
    ))
    return match(state)


def message(client, creative, text, key=None):
    key = key or uid()
    assert command(client, f"/creatives/{creative}/messages", {"id": key, "text": text}) == key
    return key


def download(client, version, name):
    response = client.get(f"{API}/versions/{version}/files/{name}")
    assert response.status_code == 200, response.text[:200]
    return response.content
