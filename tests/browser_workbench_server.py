"""Serve a built studio on an ephemeral socket with real storage and worker."""

import asyncio
import json
import os
import socket
import sys
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

import uvicorn
from PIL import Image, ImageDraw, ImageFont

from main import ROOT, create_app
from workbench_harness import Executor, Objects, archive, video_bytes


class NamespacedObjects:
    """Keep MinIO objects under a fresh prefix in the configured bucket."""

    def __init__(self, backend):
        self.backend = backend
        self.prefix = f"browser-workbench/{uuid4()}"

    def put(self, path, key, name):
        return self.backend.put(path, f"{self.prefix}/{key}", name)

    def fetch(self, descriptor, destination):
        if not descriptor["key"].startswith(f"{self.prefix}/"):
            raise ValueError("Object outside this fixture")
        self.backend.fetch(descriptor, destination)


class BrowserAuthor(Executor):
    """Let the driver separately release the original and the queued edit."""

    def __init__(self, root, objects):
        super().__init__(root / "attempts", objects)
        self.ledger = root / "dispatch.jsonl"
        self.original = asyncio.Event()
        self.edit = asyncio.Event()

    async def execute(self, job):
        with self.ledger.open("a", encoding="utf-8") as log:
            log.write(json.dumps({k: job[k] for k in ("kind", "id", "mode", "slot")}) + "\n")
        if job["mode"] == "carousel" and job["slot"] == 2:
            if job["kind"] == "creative":
                await self.original.wait()
            elif job["kind"] == "chat":
                await self.edit.wait()
        result = await super().execute(job)
        if job["kind"] == "idea" and job["slot"] == 3:
            reference = {"source": "https://example.org/story", "observation": "Вопрос в начале",
                         "likes": 1234, "comments": 0, "inspected": 4,
                         "comparison": "В других историях сразу известен ответ.",
                         "adaptation": "Вопрос задали в первой реплике, придумали новый финал."}
            if job["mode"] == "carousel":
                reference.update(roles=["story", "visual"], supporting=[{
                    "source": "https://example.org/words", "roles": ["language"], "likes": None,
                    "comments": None, "observation": "Короткий ответ вместо пояснения."}])
            result["original_reference"] = reference
        return result

    def _material(self, job, session_id):
        if job["mode"] == "video":
            return super()._material(job, session_id)
        folder = self.root / session_id
        folder.mkdir(parents=True)
        notes = []
        if job.get("base"):
            self.objects.fetch(job["base"]["source"], folder / "base.zip")
            with ZipFile(folder / "base.zip") as source:
                notes = json.loads(source.read("notes.json"))
        notes.append(job["note"])
        entries = {}
        for n in (1, 2):
            revised = any(("обложки" if n == 1 else "финальную") in note for note in notes)
            paper = Image.new("RGB", (360, 450), ("#e9f1dc", "#dce9ea")[n - 1])
            draw = ImageDraw.Draw(paper)
            draw.text((24, 28), f"STUDIO   /   0{n}", fill="#466352", font=ImageFont.load_default(size=18))
            draw.ellipse((80, 110, 280, 310), fill="#46735b" if revised else "#81a18e")
            draw.text((26, 350), ("Revised" if revised else "Original") + (" cover" if n == 1 else " ending"),
                      fill="#143b2c", font=ImageFont.load_default(size=34))
            buffer = BytesIO()
            paper.save(buffer, "PNG")
            entries[f"0{n}.png"] = buffer.getvalue()
        caption = "\n".join([job["idea"]["title"], *notes])
        entries["Подпись.txt"] = caption.encode()
        entries["Материалы.zip"] = archive(entries)

        def publish(name, data):
            local = folder / name
            local.write_bytes(data)
            return self.objects.put(local, f"fixture/{session_id}/{name}", name)

        return {
            "title": f"Исполнение {job["slot"]}", "description": caption, "session_id": session_id,
            "files": [publish(name, data) for name, data in entries.items()],
            "source": publish("source.zip", archive({"notes.json": json.dumps(notes, ensure_ascii=False)})),
        }

    async def generate(self, request):
        raise AssertionError("Unexpected legacy author invocation")


async def serve(root):
    if not (ROOT / "frontend/dist/index.html").is_file():
        raise SystemExit("Build frontend/dist before running the browser check.")
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    if any(key.startswith("PI_MINIO_") for key in os.environ):
        from workbench.infrastructure.objects import from_env

        objects = NamespacedObjects(from_env())
        storage = f"MinIO:{objects.prefix}"
    else:
        objects = Objects(root / "objects")
        storage = "filesystem"
    video_bytes()
    executor = BrowserAuthor(root, objects)
    app = create_app(store=root / "store", objects=objects, executor=executor, author=executor)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()

        class FixtureServer(uvicorn.Server):
            async def startup(self, sockets=None):
                await super().startup(sockets=sockets)
                if self.started:
                    port = listener.getsockname()[1]
                    print(json.dumps({"origin": f"http://127.0.0.1:{port}", "objects": storage}), flush=True)

        server = FixtureServer(uvicorn.Config(app, access_log=False, log_level="warning", proxy_headers=False))
        loop = asyncio.get_running_loop()
        fd = sys.stdin.fileno()

        def control():
            data = os.read(fd, 64)
            if not data:
                loop.remove_reader(fd)
                server.should_exit = True
            if b"1" in data:
                executor.original.set()
            if b"2" in data:
                executor.edit.set()

        loop.add_reader(fd, control)
        try:
            await server.serve(sockets=[listener])
        finally:
            loop.remove_reader(fd)


if __name__ == "__main__":
    asyncio.run(serve(Path(sys.argv[1])))
