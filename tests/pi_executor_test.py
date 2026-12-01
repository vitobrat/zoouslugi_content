"""Verify the Pi adapter offline, including export and recovery from object bytes."""

import asyncio
import hashlib
import io
import json
import os
import selectors
import shutil
import stat
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile, ZipInfo

import pytest
from PIL import Image

from pi_runtime.session import PiSession, _failure
from pi_runtime import render_slots
from workbench.infrastructure import executor
from workbench.infrastructure.pi_archive import MAX_FILE, inventory, unpack
from workbench.infrastructure.pi_dependencies import validate_dependencies
from workbench.infrastructure.pi_instructions import parse_result

ROOT = Path(__file__).resolve().parents[1]


class MemoryObjects:
    """Keep immutable object bytes outside all author workspaces."""

    def __init__(self):
        self.store = {}

    def put(self, path, key, name):
        data = path.read_bytes()
        assert key not in self.store
        self.store[key] = data
        return {"name": name, "key": key, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}

    def fetch(self, descriptor, destination):
        data = self.store[descriptor["key"]]
        assert hashlib.sha256(data).hexdigest() == descriptor["sha256"]
        destination.write_bytes(data)


def job(kind, mode, **fields):
    return {"id": str(uuid4()), "kind": kind, "mode": mode, "text": "Рассказ про услугу",
            "slot": 1, "attachments": [], "note": "", "idea": {"title": "Услуга",
            "description": "Для специалистов", "steps": ["Обложка", "Действие"]}, **fields}


@pytest.mark.parametrize("reason,expected", [
    ("401 auth failure. token: private-test", "/login"),
    ("usage_limit_reached private-test", "лимит"),
    ("No API key found for openai-codex private-test", "/login"),
    ("private-test unknown error", "недоступен"),
])
def test_provider_diagnostics_are_actionable_and_redacted(reason, expected):
    assert expected in str(_failure(reason, "недоступен"))
    assert "private-test" not in str(_failure(reason, "недоступен"))
    with pytest.raises(Exception) as rejected:
        PiSession._ack({"id": "p", "command": "prompt", "error": reason}, "p", "prompt")
    assert "private-test" not in str(rejected.value)


def test_ten_sessions_overlap_and_failed_idea_has_no_fabricated_result(monkeypatch, tmp_path):
    seen = []
    gate = asyncio.Event()

    @asynccontextmanager
    async def open_session(**options):
        work = options["work_dir"]
        assert options["ideas_only"] and options["model"] == "gpt-6.1-sol" and options["thinking"] == "high"
        session_id = str(uuid4())

        async def ask(prompt):
            slot = int(json.loads((work / "brief.json").read_text())["text"])
            seen.append((work, session_id, prompt.split("Твой редакционный подход: ")[1].split(" Сохрани")[0]))
            if len(seen) == 10:
                gate.set()
            await asyncio.wait_for(gate.wait(), timeout=5)
            scene = {"visual": "Сцена", "sound": "Тишина", "seconds": 2}
            return json.dumps({"title": str(slot), "description": "Описание", "steps": [scene] if slot < 10 else []})

        yield SimpleNamespace(session_id=session_id, ask=ask)

    monkeypatch.setattr(executor, "open_pi_session", open_session)
    runner = executor.PiExecutor(MemoryObjects(), tmp_path)

    async def run():
        return await asyncio.gather(*(runner.execute(job("idea", "video", text=str(i), slot=i))
                                      for i in range(1, 11)), return_exceptions=True)

    results = asyncio.run(run())
    assert [r["title"] for r in results[:9]] == [str(i) for i in range(1, 10)]
    assert isinstance(results[-1], executor.PiAttemptError)
    assert all(len(set(column)) == 10 for column in zip(*seen))
    assert all(not w.exists() for w, _, _ in seen)
    records = [json.loads(p.read_bytes()) for p in (tmp_path / "audit").glob("*.json")]
    assert {r["session_id"] for r in records} == {sid for _, sid, _ in seen}
    assert all(r["started"] <= r["pi_started"] <= r["pi_finished"] <= r["finished"] for r in records)


def test_quartet_has_one_frozen_brief_and_four_concurrent_authors(monkeypatch, tmp_path):
    seen = []
    gate = asyncio.Event()

    @asynccontextmanager
    async def open_session(**options):
        work = options["work_dir"]
        session_id = str(uuid4())

        async def ask(prompt):
            context = json.loads((work / "brief.json").read_text())
            approach = prompt.split("Визуальный приём этого исполнения: ")[1].split(" Подготовь")[0]
            seen.append((session_id, context, approach))
            if len(seen) == 4:
                gate.set()
            await asyncio.wait_for(gate.wait(), timeout=5)
            (work / "source/index.html").write_text(f"<main>{session_id}</main>")
            return json.dumps({"title": "Вариант", "description": "Подпись", "times": [0.2, 0.8]})

        yield SimpleNamespace(session_id=session_id, ask=ask)

    def offline_export(source, ready, mode, times):
        pixels = hashlib.sha256((source / "index.html").read_bytes()).digest()
        for i, _ in enumerate(times, 1):
            Image.frombytes("L", (8, 4), pixels).save(ready / f"{i:02}.png")

    monkeypatch.setattr(executor, "_render_files", offline_export)
    monkeypatch.setattr(executor, "open_pi_session", open_session)
    runner = executor.PiExecutor(MemoryObjects(), tmp_path)

    async def run():
        return await asyncio.gather(*(runner.execute(job("creative", "carousel", slot=i, note="Сохрани знак"))
                                      for i in range(1, 5)))

    results = asyncio.run(run())
    assert len({r["files"][0]["sha256"] for r in results}) == 4
    assert len({r["session_id"] for r in results}) == len({row[2] for row in seen}) == 4
    assert all(ctx == seen[0][1] for _, ctx, _ in seen)
    assert seen[0][1]["note"] == "Сохрани знак"


@pytest.mark.skipif(not (ROOT / ".runtime/browser.json").exists(), reason="Local HyperFrames browser not installed")
@pytest.mark.parametrize("mode", ["carousel", "video"])
def test_real_export_from_archive_and_chat_after_attempt_cleanup(monkeypatch, tmp_path, mode):
    objects = MemoryObjects()
    runner = executor.PiExecutor(objects, tmp_path / "external-work")
    path = tmp_path / "вложение.txt"
    path.write_text("Исходный материал", encoding="utf-8")
    attachment = objects.put(path, "original", path.name)
    turns = []

    @asynccontextmanager
    async def open_session(**options):
        work = options["work_dir"]
        turns.append(work)
        assert all(not p.exists() for p in turns[:-1])

        async def ask(prompt):
            ctx = json.loads((work / "brief.json").read_text())
            src = work / "source"
            original = work / ctx["attachments"][0]["path"]
            assert original.read_text() == "Исходный материал"
            result = {"title": "Забота", "description": "Первая подпись"}
            if mode == "carousel":
                result["times"] = [0.2, 0.7]
            if "previous_version" not in ctx:
                html = (ROOT / "node_modules/hyperframes/dist/templates/blank/index.html").read_text()
                html = html.replace("https://cdn.jsdelivr.net/npm/gsap@3.14.2/dist/", "")
                html = html.replace("1920", "480").replace("1080", "270").replace("duration=\"10\"", "duration=\"1\"")
                (src / "index.html").write_text(html)
                shutil.copyfile(ROOT / "node_modules/gsap/dist/gsap.min.js", src / "gsap.min.js")
            else:
                assert (src / "gsap.min.js").is_file() and ctx["commission_note"] == "Сохрани знак"
                assert all((work / n).is_file() for n in ctx["previous_version"]["files"])
                if ctx["note"] == "Сколько кадров?":
                    return json.dumps({"reply": "Два кадра"})
                if ctx["note"] == "Исправь обложку":
                    html = src / "index.html"
                    html.write_text(html.read_text().replace(">Title<", ">Studio<"))
                else:
                    result["description"] = "Исправленная подпись"
            (work / "result.json").write_text(json.dumps(result, ensure_ascii=False))
            return "Готово"

        yield SimpleNamespace(session_id=str(uuid4()), ask=ask)

    monkeypatch.setattr(executor, "open_pi_session", open_session)
    base = asyncio.run(runner.execute(job("creative", mode, note="Сохрани знак", attachments=[attachment])))
    names = [f["name"] for f in base["files"]]
    with ZipFile(io.BytesIO(objects.store[base["source"]["key"]])) as archive:
        assert set(archive.namelist()) == {"export.json", "source/gsap.min.js", "source/index.html", "source/originals/01.txt"}
    if mode == "carousel":
        assert names == ["01.png", "02.png", "Подпись.txt", "Материалы.zip"]
        with ZipFile(io.BytesIO(objects.store[base["files"][-1]["key"]])) as bundle:
            assert bundle.namelist() == names[:-1]
            assert Image.open(io.BytesIO(bundle.read("01.png"))).size == (480, 270)
            assert bundle.read("Подпись.txt").decode() == base["description"]
    else:
        assert names == ["Ролик.mp4", "Описание.txt"]
        assert base["files"][0]["size"] > 1024
    count = len(objects.store)
    reply = asyncio.run(runner.execute(job("chat", mode, note="Сколько кадров?", base=base)))
    assert set(reply) == {"reply", "session_id"} and count == len(objects.store)
    if mode == "carousel":
        visual_edit = asyncio.run(runner.execute(job("chat", mode, note="Исправь обложку", base=base)))
        assert visual_edit["files"][0]["sha256"] != base["files"][0]["sha256"]
        assert visual_edit["description"] == base["description"]
    monkeypatch.setattr(executor, "_render_files", lambda *args: pytest.fail("Caption-only edit rerendered"))
    edited = asyncio.run(runner.execute(job("chat", mode, note="Замени подпись", base=base)))
    assert edited["description"] == "Исправленная подпись"
    assert edited["files"][0]["sha256"] == base["files"][0]["sha256"]
    assert edited["source"]["key"] != base["source"]["key"]
    count = len(objects.store)
    no_op = asyncio.run(runner.execute(job("chat", mode, note="Замени подпись", base=edited)))
    assert set(no_op) == {"reply", "session_id"} and count == len(objects.store)


@pytest.mark.parametrize("name,mode", [
    ("../escape", stat.S_IFREG), ("source/../escape", stat.S_IFREG),
    ("source/link", stat.S_IFLNK), ("source/a\\b", stat.S_IFREG),
    ("source/.env", stat.S_IFREG), ("/source/index.html", stat.S_IFREG),
])
def test_archive_rejects_nonportable_and_linked_members(tmp_path, name, mode):
    artifact = tmp_path / "bad.zip"
    with ZipFile(artifact, "w") as archive:
        archive.writestr("source/index.html", "ok")
        archive.writestr("export.json", "{}")
        item = ZipInfo(name)
        item.external_attr = (mode | 0o600) << 16
        archive.writestr(item, "invalid")
    with pytest.raises(ValueError):
        unpack(artifact, tmp_path / "restore")
    assert not list((tmp_path / "restore").iterdir())


def test_oversize_or_linked_author_source_is_not_packed(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    path = source / "index.html"
    with path.open("wb") as stream:
        stream.truncate(MAX_FILE + 1)
    with pytest.raises(ValueError):
        inventory(source)
    path.write_bytes(b"html")
    os.link(path, source / "other.html")
    with pytest.raises(ValueError):
        inventory(source)


def test_archived_html_style_and_font_have_no_live_workspace_dependency(tmp_path):
    root = tmp_path / "source"
    assets = root / "assets"
    assets.mkdir(parents=True)
    (root / "index.html").write_text("<link rel=\"stylesheet\" href=\"assets/style.css\">")
    (assets / "style.css").write_text("@font-face{src:url(font.woff2)}")
    with pytest.raises(ValueError):
        validate_dependencies(root)
    (assets / "font.woff2").write_bytes(b"font fixture")
    validate_dependencies(root)
    (assets / "style.css").write_text("@import \"https://example.test/remote.css\";")
    with pytest.raises(ValueError):
        validate_dependencies(root)


def test_idea_and_export_envelopes_reject_incomplete_outputs(tmp_path):
    for kind, raw in (("idea", {"title": "T", "description": "D", "steps": [""]}),
                      ("creative", {"title": "T", "description": "D", "times": [0.1, 0.1]}),
                      ("chat", {"reply": "done", "files": ["unsafe"]})):
        with pytest.raises(ValueError):
            parse_result(json.dumps(raw), tmp_path, kind, "carousel")


def test_two_processes_contend_for_one_render_slot(monkeypatch, tmp_path):
    root = tmp_path / "slots"
    monkeypatch.setattr(render_slots, "_LOCK_ROOT", root)
    monkeypatch.setenv("PI_RENDER_SLOTS", "1")
    script = """
import sys
from pathlib import Path
from pi_runtime import render_slots
render_slots._LOCK_ROOT = Path(sys.argv[1])
print("started", flush=True)
with render_slots.render_slot():
    print("entered", flush=True)
"""
    proc = None
    try:
        with render_slots.render_slot():
            proc = subprocess.Popen([sys.executable, "-c", script, str(root)], stdout=subprocess.PIPE)
            assert proc.stdout.readline() == b"started\n"
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                assert not selector.select(timeout=0.25)
        assert proc.communicate(timeout=3)[0] == b"entered\n"
    finally:
        if proc and proc.poll() is None:
            proc.kill()
            proc.communicate()


@pytest.mark.skipif(not (shutil.which("bwrap") or (ROOT / ".runtime/bubblewrap/usr/bin/bwrap").exists()),
                    reason="Local Bubblewrap not installed")
def test_author_shell_mounts_external_attempt_only(tmp_path):
    work = tmp_path / "attempt/work"
    work.mkdir(parents=True)
    (work.parent / "private.txt").write_text("private")
    (tmp_path / "sibling").mkdir()
    (work / "input.txt").write_text("public")
    command = """
set -eu
test "$(cat "$PI_WORK_DIR/input.txt")" = public
test ! -e "$PI_WORK_DIR/../private.txt"
test ! -e "$PI_WORK_DIR/../../sibling"
test ! -e "$ORIGINAL_HOME/.pi/agent/auth.json"
test -r brand_assets/frame.md
test -r ../zoouslugi_ai_rules/project_essence.md
echo ok > "$PI_WORK_DIR/done"
""".replace("$ORIGINAL_HOME", str(Path.home()))
    subprocess.run([sys.executable, "-I", str(ROOT / "pi_runtime/local_shell.py"), command], check=True,
                   env={**os.environ, "PI_STUDIO_WORK_DIR": str(work), "PI_STUDIO_IMAGE_DIR": str(work / "images")})
    assert (work / "done").read_text().strip() == "ok"
