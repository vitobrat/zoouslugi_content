"""Execute a single workbench job against real Pi and immutable object storage."""

import asyncio
import json
import logging
import os
import re
import shutil
import stat
import tempfile
import time
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

from PIL import Image

from pi_runtime import open_pi_session
from pi_runtime.render_slots import render_slot
from pi_runtime.snapshots import export
from pi_runtime.video import render
from workbench.application.ports import Objects
from workbench.domain.model import descriptor
from workbench.infrastructure.pi_archive import (
    MAX_ARCHIVE, MAX_FILE, MAX_TREE, MIB, digest, inventory, pack, regular, unpack,
)
from workbench.infrastructure.pi_instructions import instructions, parse_result
from workbench.infrastructure.pi_dependencies import validate_dependencies

MODEL = "gpt-6.1-sol"
LOG = logging.getLogger(__name__)
_WORKSPACE = re.compile(
    r"pi-work-(?P<job>[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})-"
    r"(?P<attempt>[0-9a-f]{32})-[a-z0-9_]{8}"
)


class PiAttemptError(RuntimeError):
    """Carry the real RPC identity to a failed job receipt."""

    def __init__(self, message: str, session_id: str):
        super().__init__(message)
        self.session_id = session_id


async def _offload(fn, *args):
    # A cancelled transfer/render must stop using the directory before cleanup.
    task = asyncio.create_task(asyncio.to_thread(fn, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        try:
            await task
        finally:
            raise


def _record(path: Path, receipt: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(receipt, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def _media_names(mode: str, times: list) -> list[str]:
    return ["Ролик.mp4"] if mode == "video" else [f"{i:02}.png" for i in range(1, len(times) + 1)]


def _render_files(source: Path, ready: Path, mode: str, times: list) -> None:
    with render_slot():
        if mode == "video":
            render(source, ready / "Ролик.mp4")  # Includes isolated FFprobe validation.
        else:
            export(source, ready, times)
            for name in _media_names(mode, times):
                path = ready / name
                regular(path, MAX_FILE)
                with Image.open(path, formats=["PNG"]) as image:
                    if image.width * image.height > 32_000_000:
                        raise ValueError("Размер кадра карусели слишком велик.")
                    image.verify()
                with Image.open(path, formats=["PNG"]) as image:
                    image.load()


class PiExecutor:
    """Run independent Pi attempts; only the completed export is publishable."""

    def __init__(self, objects: Objects, work_root: Path):
        self.objects = objects
        self.root = Path(work_root).resolve()

    def clean_orphaned_attempts(self) -> None:
        """Remove only private directories bound to an executor audit receipt."""
        if not self.root.is_dir() or self.root.resolve() != self.root:
            return
        for stage in self.root.iterdir():
            match = _WORKSPACE.fullmatch(stage.name)
            if not match:
                continue
            info = stage.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
                continue
            job, attempt = match.groups()
            path = self.root / "audit" / f"{job}-{attempt}.json"
            marker = stage / ".pi-workspace"
            try:
                regular(path, MIB)
                receipt = json.loads(path.read_bytes())
                regular(marker, 128)
                owned = marker.read_bytes() == stage.name.encode("ascii")
            except (FileNotFoundError, ValueError, RecursionError):
                continue
            if (owned and isinstance(receipt, dict) and receipt.get("id") == job
                    and receipt.get("attempt") == attempt and receipt.get("workspace") == stage.name):
                shutil.rmtree(stage)

    async def execute(self, job: dict) -> dict:
        """Resolve frozen inputs, run one RPC session, then verify and publish."""
        key = str(UUID(job["id"]))
        kind, mode = job["kind"], job["mode"]
        if kind not in {"idea", "revise_idea", "creative", "chat"} or mode not in {"video", "carousel"}:
            raise ValueError("Неизвестный тип задания Pi.")
        is_idea = kind in {"idea", "revise_idea"}
        self.root.mkdir(parents=True, mode=0o700, exist_ok=True)
        audit = self.root / "audit"
        audit.mkdir(mode=0o700, exist_ok=True)
        attempt = uuid4().hex
        record_path = audit / f"{key}-{attempt}.json"
        receipt = {"id": key, "attempt": attempt, "kind": kind, "mode": mode, "slot": job["slot"],
                   "started": time.time(), "phase": "restore", "model": MODEL, "thinking": "high"}
        _record(record_path, receipt)
        try:
            with tempfile.TemporaryDirectory(dir=self.root, prefix=f"pi-work-{key}-{attempt}-") as directory:
                stage = Path(directory)
                (stage / ".pi-workspace").write_bytes(stage.name.encode("ascii"))
                receipt["workspace"] = stage.name
                _record(record_path, receipt)
                work = stage / "work"
                work.mkdir(mode=0o700)
                context, sources, previous = await _offload(self._prepare, job, work, stage)
                prompt = await _offload(instructions, job, work, context)
                receipt.update(phase="pi", pi_started=time.time())
                _record(record_path, receipt)
                try:
                    async with open_pi_session(model=MODEL, thinking="high", timeout=1200,
                                               work_dir=work, ideas_only=is_idea,
                                               image_output=work / "images") as pi:
                        receipt["session_id"] = pi.session_id
                        _record(record_path, receipt)
                        answer = await pi.ask(prompt)
                except TimeoutError as error:
                    raise ValueError("Pi не завершил ход за 20 минут.") from error
                finally:
                    receipt["pi_finished"] = time.time()
                receipt["phase"] = "validate"
                _record(record_path, receipt)
                result = parse_result(answer, work, kind, mode)
                if not is_idea and "reply" not in result:
                    receipt["phase"] = "export"
                    _record(record_path, receipt)
                    result = await _offload(self._finish, job, work, stage, attempt,
                                            result, sources, previous, context["attachments"])
                if "source" in result:
                    receipt["source_sha256"] = result["source"]["sha256"]
                    receipt["file_sha256"] = {f["name"]: f["sha256"] for f in result["files"]}
                receipt["outcome"] = "ready"
                return {**result, "session_id": receipt["session_id"]}
        except BaseException as error:
            # Raw provider errors and user/assistant messages never enter audit logs.
            receipt.update(outcome="failed", error_type=type(error).__name__)
            if isinstance(error, Exception) and "session_id" in receipt:
                raise PiAttemptError(str(error), receipt["session_id"]) from error
            raise
        finally:
            receipt["finished"] = time.time()
            _record(record_path, receipt)
            LOG.info("Pi attempt %s session=%s outcome=%s seconds=%.3f", key, receipt.get("session_id"),
                     receipt["outcome"], receipt["finished"] - receipt["started"])

    def _prepare(self, job: dict, work: Path, stage: Path) -> tuple[dict, dict, dict | None]:
        mode, kind = job["mode"], job["kind"]
        previous = None
        old_hashes = {}
        originals = []
        if kind == "chat":
            base = job["base"]
            archive = stage / "base.zip"
            src = descriptor(base["source"])
            if src["size"] > MAX_ARCHIVE:
                raise ValueError("Архив исходников слишком большой.")
            self.objects.fetch(src, archive)
            previous = unpack(archive, stage / "restored")
            if (not isinstance(previous, dict) or previous.get("version") != 1
                    or previous.get("mode") != mode or previous.get("description") != base["description"]):
                raise ValueError("Исходник не совпадает с текущей версией.")
            (stage / "restored/source").rename(work / "source")
            old_hashes = inventory(work / "source")
            originals = previous["originals"]
            names = _media_names(mode, previous.get("times", []))
            receipts = {item["name"]: descriptor(item) for item in base["files"]}
            if sum(receipts[n]["size"] for n in names) > MAX_TREE:
                raise ValueError("Готовая версия превышает допустимый размер.")
            for name in names:
                private = stage / "base-media" / name
                private.parent.mkdir(exist_ok=True)
                self.objects.fetch(receipts[name], private)
                (work / "previous").mkdir(exist_ok=True)
                shutil.copyfile(private, work / "previous" / name)
        else:
            (work / "source").mkdir()
        attachments = [descriptor(item) for item in job.get("attachments", [])]
        if len(attachments) > 8 or sum(a["size"] for a in attachments) > 32 * MIB:
            raise ValueError("Слишком большие вложения брифа.")
        expected = []
        for index, item in enumerate(attachments, 1):
            suffix = Path(item["name"]).suffix.lower()
            filename = f"{index:02}" + (suffix if re.fullmatch(r"\.[a-z0-9]{1,12}", suffix) else ".bin")
            path = work / "source/originals" / filename
            expected.append({"name": item["name"], "path": path.relative_to(work).as_posix(), "sha256": item["sha256"]})
            if previous is None:
                path.parent.mkdir(exist_ok=True)
                self.objects.fetch(item, path)
        if previous is None:
            originals = expected
        elif expected and expected != originals:
            raise ValueError("Вложения не совпадают с исходной версией.")
        self._check_originals(work, originals)
        context = {k: job.get(k) for k in ("mode", "text", "note", "idea", "messages")}
        context["attachments"] = originals
        if previous is not None:
            context["previous_version"] = {k: previous[k] for k in ("title", "description", "times")}
            context["previous_version"]["files"] = [f"previous/{n}" for n in names]
            context["commission_note"] = previous.get("commission_note", "")
        return context, old_hashes, previous

    @staticmethod
    def _check_originals(work: Path, originals: list) -> None:
        for item in originals:
            if not re.fullmatch(r"source/originals/[0-9]{2}\.[a-z0-9]{1,12}", item["path"]):
                raise ValueError("Недопустимый путь оригинала.")
            path = work / item["path"]
            regular(path, 32 * MIB)
            if digest(path) != item["sha256"]:
                raise ValueError("Изменены байты оригинального вложения.")

    def _finish(self, job: dict, work: Path, stage: Path, attempt: str,
                result: dict, old_hashes: dict, previous: dict | None, originals: list) -> dict:
        mode = job["mode"]
        title, description = result["title"], result["description"]
        times = result.get("times", [])
        if job["kind"] == "creative" and mode == "carousel" and len(times) != len(job["idea"]["steps"]):
            raise ValueError("Количество карточек не совпадает с заказанным сценарием.")
        source = work / "source"
        hashes = inventory(source)
        # Original paths and hashes come from the frozen job or verified base, never author JSON.
        self._check_originals(work, originals)
        unchanged = previous is not None and hashes == old_hashes and times == previous["times"]
        if unchanged and description == previous["description"]:
            return {"reply": "Материал не изменился. Текущая версия сохранена."}
        meta = {"version": 1, "mode": mode, "times": times, "title": title,
                "description": description, "originals": originals,
                "commission_note": previous.get("commission_note", "") if previous else job.get("note", "")}
        archive = stage / "source.zip"
        pack(source, hashes, meta, archive)
        ready = stage / "ready"
        ready.mkdir()
        names = _media_names(mode, times)
        if unchanged:
            for name in names:
                shutil.copyfile(stage / "base-media" / name, ready / name)
        else:
            unpack(archive, stage / "export")
            validate_dependencies(stage / "export/source")
            _render_files(stage / "export/source", ready, mode, times)
        sizes = [regular(ready / n, MAX_TREE) for n in names]
        if not all(sizes) or sum(sizes) > MAX_TREE:
            raise ValueError("Готовые файлы пусты или превышают допустимый размер.")
        if previous is not None and not unchanged and description == previous["description"]:
            saved = {item["name"]: item["sha256"] for item in job["base"]["files"]}
            if names == _media_names(mode, previous["times"]) and all(digest(ready / n) == saved[n] for n in names):
                return {"reply": "В готовом материале нет изменений. Сохранена текущая версия."}
        caption = "Подпись.txt" if mode == "carousel" else "Описание.txt"
        (ready / caption).write_text(description, encoding="utf-8")
        names.append(caption)
        if mode == "carousel":
            with ZipFile(ready / "Материалы.zip", "x", allowZip64=False) as bundle:
                for name in names:
                    bundle.write(ready / name, name)
            names.append("Материалы.zip")
        prefix = "attempts/{}/{}".format(job["id"], attempt)
        files = [self.objects.put(ready / n, f"{prefix}/files/{i}", n) for i, n in enumerate(names, 1)]
        src = self.objects.put(archive, f"{prefix}/source", "source.zip")
        return {"title": title, "description": description, "files": files, "source": src}
