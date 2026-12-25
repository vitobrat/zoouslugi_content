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
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
from zipfile import ZipFile, ZipInfo

import pytest
from PIL import Image

from pi_runtime.session import PiSession, _failure
from pi_runtime import render_slots
from pi_runtime.render_error import describe
from workbench.infrastructure import executor
from workbench.infrastructure.pi_archive import MAX_FILE, inventory, unpack
from workbench.infrastructure.pi_dependencies import validate_dependencies
from workbench.infrastructure.pi_instructions import instructions, parse_result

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


@pytest.mark.parametrize("kind,expected", [
    ("idea", 1), ("revise_idea", 1), ("plan_content", 1), ("plan_styles", 1),
    ("plan_visuals", 0), ("creative", 0), ("chat", 0),
])
def test_idea_editor_only_reaches_first_stage(tmp_path, kind, expected):
    task = job(kind, "video", idea_count=3, creative_count=2)
    prompt = instructions(task, tmp_path, {"text": task["text"]})
    skill = ROOT / "workbench/infrastructure/idea_skills/no-ai-slop"
    for name in ("SKILL.md", "eval.md", "huy-tieu-ru.md"):
        document = (skill / name).read_text()
        assert prompt.count(document) == expected
        assert document not in (tmp_path / "brief.json").read_text()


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


@pytest.mark.parametrize("reason,category,delay", [
    ("HTTP 503: server_is_overloaded. Retry-After: 320", "overload", 320),
    ("429: rate_limit_exceeded", "rate_limit", None),
    ("You have hit your ChatGPT usage limit. Try again in ~12 min.", "quota", 720),
    ("context_length_exceeded", "context", None),
    ("Codex SSE response headers timed out after 500ms", "timeout", None),
    ("fetch failed ECONNRESET", "network", None),
    ("HTTP 500: internal error", "server", None),
    ("model_not_found", "model", None),
    ("content_policy_violation", "content", None),
])
def test_safe_provider_categories(reason, category, delay):
    failure = _failure(reason + " private-test", "недоступен")
    assert failure.diagnostic["category"] == category
    assert failure.diagnostic.get("retry_seconds") == delay
    assert "private-test" not in str(failure) + str(failure.diagnostic)


def test_provider_failure_reaches_audit_and_only_its_own_phoenix_span(monkeypatch, tmp_path):
    monkeypatch.setenv("PI_TRACING", "1")

    @asynccontextmanager
    async def open_session(**options):
        async def ask(prompt):
            with options["trace_log"].open("a") as out:
                for stop in ("toolUse", "error"):
                    out.write(json.dumps({"event": "request", "time": 1}) + "\n")
                    out.write(json.dumps({"event": "response", "time": 2, "stopReason": stop}) + "\n")
            session = PiSession(None, "fixture", 5)
            session._responses = 2
            raise session._provider_failure("HTTP 503: server_is_overloaded private-test", "error")

        yield SimpleNamespace(session_id="test-id", ask=ask)

    monkeypatch.setattr(executor, "open_pi_session", open_session)
    runner = executor.PiExecutor(MemoryObjects(), tmp_path)
    with pytest.raises(executor.PiAttemptError, match="запрос №2.*HTTP 503.*перегружен") as error:
        asyncio.run(runner.execute(job("idea", "carousel")))
    receipt = next((tmp_path / "audit").glob("*.json")).read_text()
    trace = next((tmp_path / "traces").glob("*.jsonl"))
    assert "private-test" not in receipt + trace.read_text() + str(error.value)
    info = json.loads(receipt)["provider_error"]
    root, first, second = executor.tracing.spans(trace)
    assert not first.status.message and "provider_error" not in str(first.attributes)
    for span in (root, second):
        assert span.status.message == str(error.value)
        meta = next(a.value.string_value for a in span.attributes if a.key == "metadata")
        assert json.loads(meta)["provider_error"] == info


def test_ten_sessions_overlap_and_failed_idea_has_no_fabricated_result(monkeypatch, tmp_path):
    seen = []
    gate = asyncio.Event()

    @asynccontextmanager
    async def open_session(**options):
        work = options["work_dir"]
        assert options["ideas_only"] and options["model"] == "gpt-6.2-astra" and options["thinking"] == "high"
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


def test_idea_cannot_substitute_a_self_reported_reference(monkeypatch, tmp_path):
    @asynccontextmanager
    async def open_session(**options):
        async def ask(prompt):
            return json.dumps({"title": "Сценарий", "description": "Описание",
                               "reference": "https://example.org/invented",
                               "steps": [{"visual": "Кадр", "text": "Реплика"}]})
        yield SimpleNamespace(session_id="test", ask=ask)

    monkeypatch.setattr(executor, "open_pi_session", open_session)
    runner = executor.PiExecutor(MemoryObjects(), tmp_path)
    with pytest.raises(executor.PiAttemptError, match="референса"):
        asyncio.run(runner.execute(job("idea", "carousel", reference_group=str(uuid4()))))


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


def _layout_diagnostic(*, runtime_ok=True, diagnostic="CLI process_failed."):
    finding = {"code": "text_box_overflow", "severity": "error",
               "message": "Text extends outside its nearest visual/container box.",
               "selector": "#caption", "sourceFile": "index.html", "time": 1.25}
    report = {"ok": False, "browserSkipped": False,
              "layout": {"ok": False, "errorCount": 1, "findings": [finding]},
              "runtime": {"ok": runtime_ok, "findings": []}}
    return describe("check", {"ok": False, "diagnostic": diagnostic, "exit_code": 1, "report": report})


def _session(monkeypatch, handler):
    seen = []

    @asynccontextmanager
    async def open_session(**options):
        work = options["work_dir"]
        session = {"id": str(uuid4()), "prompts": [], "closed": False}
        seen.append(session)

        async def ask(prompt):
            session["prompts"].append(prompt)
            return handler(work, len(session["prompts"]), prompt)

        try:
            yield SimpleNamespace(session_id=session["id"], ask=ask)
        finally:
            session["closed"] = True

    monkeypatch.setattr(executor, "open_pi_session", open_session)
    return seen


def _envelope():
    return json.dumps({"title": "Сцена", "description": "Для специалистов"})


def test_carousel_native_clock_failure_gets_one_same_session_correction(monkeypatch, tmp_path):
    def author(work, turn, prompt):
        if turn == 2:
            assert "globalTime" in prompt and (work.parent / "repair-only").is_file()
        (work / "source/index.html").write_text(f"clock {turn}")
        return json.dumps({"title": "Кадры", "description": "Подпись", "times": [0.5, 1.5]})

    def render(source, ready, mode, times):
        if (source / "index.html").read_text() == "clock 1":
            finding = {"code": "check_runtime_failure", "severity": "error", "selector": "[data-composition-id]",
                       "message": "timeline.globalTime is not a function\nrecordsOf (pptr:evaluate;Module.runBrowserCheck)"}
            report = {"ok": False, "browserSkipped": True,
                      "runtime": {"ok": False, "errorCount": 1, "findings": [finding]}}
            raise ValueError(describe("check", {"ok": False, "report": report, "exit_code": 1,
                                                "diagnostic": "CLI process_failed."}))
        for n in ("01.png", "02.png"):
            Image.new("RGB", (4, 4)).save(ready / n)

    sessions = _session(monkeypatch, author)
    monkeypatch.setattr(executor, "_render_files", render)
    result = asyncio.run(executor.PiExecutor(MemoryObjects(), tmp_path).execute(job("creative", "carousel")))
    assert len(result["files"]) == 4 and len(sessions) == 1 and len(sessions[0]["prompts"]) == 2


def test_manual_retry_recovers_assets_and_republishes_without_another_author(monkeypatch, tmp_path):
    images = [f"pi-image-{uuid4()}.png" for _ in range(3)]
    objects = MemoryObjects()
    first = job("creative", "video", creative_id=str(uuid4()))
    calls = []

    def author(work, turn, prompt):
        calls.append(work)
        if len(calls) == 1:
            (work / "images").mkdir()
            for index, name in enumerate(images):
                Image.new("RGB", (4, 4), (index, 0, 0)).save(work / "images" / name)
            (work / "source/index.html").write_text("draft")
            raise ValueError("fourth image failed")
        assert (work / "source/index.html").read_text() == "draft"
        for index, name in enumerate(images):
            assert Image.open(work / "images" / name).getpixel((0, 0)) == (index, 0, 0)
        (work / "source/index.html").write_text("final")
        return _envelope()

    def retry(parent):
        key = str(uuid4())
        return {**parent, "id": key, "retry_attempt_id": key, "retry_parent": parent["id"],
                "retry_diagnostic": "failure"}

    def run(command):
        return asyncio.run(executor.PiExecutor(objects, tmp_path).execute(command))

    _session(monkeypatch, author)
    monkeypatch.setattr(executor, "_render_files", lambda source, ready, mode, times:
                        (ready / "Ролик.mp4").write_bytes((source / "index.html").read_bytes()))
    with pytest.raises(executor.PiAttemptError, match="fourth image"):
        run(first)
    with pytest.raises(ValueError, match="другой версии"):
        run({**retry(first), "creative_id": str(uuid4())})
    second = retry(first)
    with monkeypatch.context() as patch:
        def fail(*args):
            raise OSError("storage failure")
        patch.setattr(objects, "put", fail)
        with pytest.raises(executor.PiAttemptError, match="storage failure"):
            run(second)
    result = run(retry(second))
    assert len(calls) == 2 and objects.store[result["files"][0]["key"]] == b"final"
    (tmp_path / "drafts" / first["id"] / images[0]).write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="целостность"):
        run(retry(first))


@pytest.mark.parametrize("kind", ["creative", "chat"])
def test_explicit_retry_corrects_existing_source_once_before_publication(monkeypatch, tmp_path, kind):
    objects = MemoryObjects()
    runner = executor.PiExecutor(objects, tmp_path)
    outputs = []

    def author(work, turn, prompt):
        src = work / "source/index.html"
        if turn == 1:
            if not src.exists():
                src.write_text("original")
            elif kind == "chat":
                assert src.read_text() == "original"
                src.write_text("edit")
        else:
            assert src.read_text() == ("original" if kind == "creative" else "edit")
            assert "text_box_overflow" in prompt and "#caption" in prompt and "1.25" in prompt
            src.write_text("corrected")
        return _envelope()

    sessions = _session(monkeypatch, author)

    def checked(source, ready, mode, times):
        contents = (source / "index.html").read_bytes()
        (ready / "Ролик.mp4").write_bytes(contents)
        outputs.append(ready)
        if failing[0]:
            failing[0] = False
            raise ValueError(_layout_diagnostic())

    monkeypatch.setattr(executor, "_render_files", checked)
    failing = [False]
    fields = {}
    if kind == "chat":
        base = asyncio.run(runner.execute(job("creative", "video")))
        fields["base"] = base
        sessions.clear()
        outputs.clear()
    saved = objects.store.copy()
    failing[0] = True
    command = job(kind, "video", retry_diagnostic="Предыдущая попытка не завершилась.", **fields)
    if kind == "chat":
        command["retry_attempt_id"] = command["id"]
    result = asyncio.run(runner.execute(command))
    assert len(sessions) == 1 and len(sessions[0]["prompts"]) == 2 and sessions[0]["closed"]
    assert sessions[0]["id"] == result["session_id"]
    assert len(outputs) == len(set(outputs)) == 2
    assert all(objects.store[k] == v for k, v in saved.items())
    assert objects.store[result["files"][0]["key"]] == b"corrected"
    assert len(objects.store) == len(saved) + 3
    record = json.loads(next((tmp_path / "audit").glob(command["id"] + "-*.json")).read_bytes())
    assert record["turns_started"] == record["turns_confirmed"] == 2
    assert record["rejections"] == [{"turn": 1, "file": "source/index.html"}]
    if kind == "chat":
        for binding in (None, command["id"]):
            stale = job("chat", "video", base=base, retry_diagnostic=command["retry_diagnostic"])
            if binding:
                stale["retry_attempt_id"] = binding
            failing[0] = True
            with pytest.raises(executor.PiAttemptError):
                asyncio.run(runner.execute(stale))
            assert len(sessions[-1]["prompts"]) == 1


@pytest.mark.parametrize("reason,confirmed", [
    ("ordinary", 1), ("pi_timeout", 0), ("unknown_pi", 0), ("render_timeout", 1),
    ("mixed_check", 1), ("check_deadline", 1), ("raw_stderr", 1), ("storage", 1), ("os", 1),
    ("budget", 1),
])
def test_only_confirmed_local_rejections_can_receive_another_turn(monkeypatch, tmp_path, reason, confirmed):
    objects = MemoryObjects()
    command = job("creative", "video")
    if reason != "ordinary":
        command["retry_diagnostic"] = "Ручной повтор"
    calls = []

    def author(work, turn, prompt):
        if reason == "pi_timeout":
            raise TimeoutError
        if reason == "unknown_pi":
            raise ValueError("Pi не вернул все поля готового материала.")
        (work / "source/index.html").write_text("current")
        return _envelope()

    sessions = _session(monkeypatch, author)
    clock = [0]

    def render_checked(source, ready, mode, times):
        if reason == "storage":
            (ready / "Ролик.mp4").write_bytes(b"fixture")
            return
        if reason == "os":
            raise OSError("no space left")
        if reason == "render_timeout":
            raise ValueError("Истекло время рендера.")
        if reason == "mixed_check":
            raise ValueError(_layout_diagnostic(runtime_ok=False))
        if reason == "check_deadline":
            raise ValueError(_layout_diagnostic(diagnostic="CLI deadline."))
        if reason == "raw_stderr":
            raise ValueError(str(_layout_diagnostic()))
        if reason == "budget":
            clock[0] += executor.MODEL_BUDGET + 1
        raise ValueError(_layout_diagnostic())

    def put(path, key, name):
        calls.append(name)
        raise ValueError("Pi не вернул все поля готового материала.")

    monkeypatch.setattr(executor, "_render_files", render_checked)
    monkeypatch.setattr(objects, "put", put)

    async def run():
        loop = asyncio.get_running_loop()
        original_time = loop.time
        monkeypatch.setattr(loop, "time", lambda: original_time() + clock[0])
        await executor.PiExecutor(objects, tmp_path).execute(command)

    with pytest.raises(executor.PiAttemptError):
        asyncio.run(run())
    assert len(sessions) == 1 and len(sessions[0]["prompts"]) == 1
    assert calls == (["Ролик.mp4"] if reason == "storage" else [])
    receipt = json.loads(next((tmp_path / "audit").glob("*.json")).read_bytes())
    assert receipt["session_id"] == sessions[0]["id"]
    assert receipt["turns_started"] == 1 and receipt["turns_confirmed"] == confirmed


def test_second_source_rejection_records_private_bounded_paths_not_bytes(monkeypatch, tmp_path):
    def author(work, turn, prompt):
        source = work / "source"
        (source / "index.html").write_text("<html>private manuscript</html>")
        (source / ".notes").write_text("private manuscript")
        (source / "access-token.txt").write_text("secret")
        if turn == 2:
            assert "source/.notes" in prompt
        return _envelope()

    sessions = _session(monkeypatch, author)
    objects = MemoryObjects()
    with pytest.raises(executor.PiAttemptError, match=r"source/\.notes"):
        asyncio.run(executor.PiExecutor(objects, tmp_path).execute(job("creative", "video", retry_diagnostic="да")))
    receipt = json.loads(next((tmp_path / "audit").glob("*.json")).read_bytes())
    assert not objects.store and len(sessions) == 1 and len(sessions[0]["prompts"]) == 2
    assert receipt["turns_confirmed"] == 2 and receipt["outcome"] == "failed"
    assert receipt["rejections"] == [{"turn": n, "file": "source/.notes"} for n in (1, 2)]
    assert {e["path"] for e in receipt["source_manifest"]["files"]} == {"source/index.html", "source/.notes"}
    assert not any(word in json.dumps(receipt) for word in ("private manuscript", "access-token", "secret"))


def test_stopping_during_local_check_preserves_cancellation_not_a_repair(monkeypatch, tmp_path):
    def author(work, turn, prompt):
        (work / "source/index.html").write_text("current")
        return _envelope()

    sessions = _session(monkeypatch, author)
    finish = threading.Event()

    async def run():
        loop = asyncio.get_running_loop()
        started = asyncio.Event()

        def delayed(*args):
            loop.call_soon_threadsafe(started.set)
            assert finish.wait(timeout=5)
            raise ValueError(_layout_diagnostic())

        monkeypatch.setattr(executor, "_render_files", delayed)
        task = asyncio.create_task(executor.PiExecutor(MemoryObjects(), tmp_path).execute(
            job("creative", "video", retry_diagnostic="retry")
        ))
        try:
            await asyncio.wait_for(started.wait(), timeout=5)
            task.cancel()
        finally:
            finish.set()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert len(sessions) == 1 and len(sessions[0]["prompts"]) == 1


def test_fix_result_envelope_before_any_export(monkeypatch, tmp_path):
    def author(work, turn, prompt):
        source = work / "source/index.html"
        if turn == 1:
            source.write_text("unchanged source")
            return "не JSON"
        assert "result.json" in prompt and source.read_text() == "unchanged source"
        return _envelope()

    exports = []

    def local_export(source, ready, mode, times):
        exports.append(ready)
        (ready / "Ролик.mp4").write_bytes(b"fixture")

    sessions = _session(monkeypatch, author)
    monkeypatch.setattr(executor, "_render_files", local_export)
    objects = MemoryObjects()
    result = asyncio.run(executor.PiExecutor(objects, tmp_path).execute(
        job("creative", "video", retry_diagnostic="Предыдущий отказ")
    ))
    assert len(exports) == len(sessions) == 1 and len(sessions[0]["prompts"]) == 2
    assert result["source"]["key"] in objects.store
