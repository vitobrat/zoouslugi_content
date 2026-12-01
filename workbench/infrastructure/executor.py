"""Execute a single workbench job against real Pi and immutable object storage."""

import ast
import asyncio
import json
import logging
import os
import re
import shutil
import stat
import tempfile
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4
from zipfile import ZipFile

from PIL import Image

from pi_runtime import open_pi_session
from pi_runtime.render_error import CompositionDiagnostic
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
MODEL_BUDGET = 1200
_WORKSPACE = re.compile(
    r"pi-work-(?P<job>[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})-"
    r"(?P<attempt>[0-9a-f]{32})-[a-z0-9_]{8}"
)


class PiAttemptError(RuntimeError):
    """Carry the real RPC identity to a failed job receipt."""

    def __init__(self, message: str, session_id: str):
        super().__init__(message)
        self.session_id = session_id


@dataclass(frozen=True)
class _Prepared:
    title: str
    description: str
    files: tuple[Path, ...]
    archive: Path


_PRIVATE = re.compile(r"auth|credential|secret|passwd|password|token|bearer|api[-_]?key|cookie|"
                      r"id_(?:rsa|ed25519)|\.npmrc|(?:^|[.])env(?:$|[.])|"
                      r"\.(?:pem|pfx|key)$|sk[-_]|[A-Za-z0-9_-]{32,}", re.I)


def _safe_path(raw: object) -> str:
    if not isinstance(raw, str) or not raw or len(raw) > 160:
        return "[имя скрыто]"
    parts = raw.split("/")
    if (len(parts) > 12 or _PRIVATE.search(raw)
            or any(p in {"", ".", ".."} or not re.fullmatch(r"[\w. -]{1,60}", p) for p in parts)):
        return "[имя скрыто]"
    return raw


class _AuthorRejection(ValueError):
    """Only raised at a known author-owned, pre-publication validation boundary."""

    def __init__(self, detail: str, filename: str):
        self.filename = _safe_path(filename)
        super().__init__(f"{detail} ({self.filename})")


_ENVELOPE_ERRORS = {
    "Ответ Pi превышает размер структурированного результата.",
    "Pi не вернул ожидаемый JSON результата.", "Pi не вернул объект результата.",
    "Pi не вернул все поля готового материала.", "Текст отсутствует или слишком длинный.",
    "Нужны времена показа карточек от 0 до 300 секунд.",
    "Времена показа карточек должны возрастать.", "Недопустимый тип, ссылка или размер файла.",
}
_TREE_ERRORS = {
    "Не найдена папка исходников.", "Не создан редактируемый source/index.html.",
    "Слишком много файлов в исходнике.", "Исходник превышает 256 МиБ.",
    "Недопустимый тип, ссылка или размер файла.",
}
_DEPENDENCY_ERRORS = {
    "Для srcset сохраните изображение отдельным файлом вместо data URI.",
    "Недопустимый дескриптор изображения в srcset.",
    "Используйте пути к ресурсам относительно исходника, без base href.",
    "Слишком большой текстовый файл композиции.",
}


def _checked(fn, errors: set[str], filename: str, *args):
    try:
        return fn(*args)
    except ValueError as exc:
        message = str(exc)
        if message in errors:
            if fn is inventory and message == "Не создан редактируемый source/index.html.":
                filename = "source/index.html"
            raise _AuthorRejection(message, filename) from exc
        if fn is inventory and (m := re.fullmatch(r"Недопустимый путь в архиве исходников: (.{1,160})\.", message)):
            try:
                name = ast.literal_eval(m[1])
            except (ValueError, SyntaxError):
                name = ""
            raise _AuthorRejection("Недопустимый путь в архиве исходников.", name) from exc
        if fn is validate_dependencies and (m := re.fullmatch(r"В исходнике (.{1,1024}) не сохранён локальный ресурс\.", message)):
            raise _AuthorRejection("В исходнике не сохранён локальный ресурс.", f"source/{m[1]}") from exc
        raise


def _manifest(source: Path) -> dict:
    """Describe at most 64 author files, without reading bytes or following links."""
    files = []
    seen = 0
    try:
        if source.resolve() != source or not source.is_dir():
            return {"files": files, "unavailable": True}
        pending = [source]
        while pending:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    seen += 1
                    if seen > 256 or len(files) >= 64:
                        return {"files": files, "truncated": True}
                    p = Path(entry.path)
                    if entry.name in {".git", ".hyperframes", "node_modules"} or _PRIVATE.search(entry.name):
                        continue
                    name = _safe_path(p.relative_to(source.parent).as_posix())
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(p)
                    elif entry.is_file(follow_symlinks=False):
                        info = entry.stat(follow_symlinks=False)
                        if info.st_nlink == 1:
                            files.append({"path": name, "size": info.st_size})
    except (OSError, RuntimeError):
        return {"files": files, "unavailable": True}
    return {"files": files, "truncated": False}


async def _offload(fn, *args):
    # A cancelled transfer/render must stop using the directory before cleanup.
    task = asyncio.create_task(asyncio.to_thread(fn, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError as cancelled:
        # A late validator rejection cannot turn a stopped attempt into a repair.
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not task.cancelled():
            task.exception()
        raise cancelled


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
                   "started": time.time(), "phase": "restore", "model": MODEL, "thinking": "high",
                   "turns_started": 0, "turns_confirmed": 0}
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
                retry = job.get("retry_diagnostic")
                repair_allowed = not is_idea and isinstance(retry, str) and bool(retry.strip())
                # Chat context can be inherited from an earlier creative/turn. A copied
                # diagnostic is not permission for another paid turn on the new job.
                if kind == "chat" or "retry_attempt_id" in job:
                    repair_allowed = repair_allowed and job.get("retry_attempt_id") == key
                requires_edit = False
                loop = asyncio.get_running_loop()
                deadline = loop.time() + MODEL_BUDGET
                async with AsyncExitStack() as session:
                    pi = await session.enter_async_context(open_pi_session(
                        model=MODEL, thinking="high", timeout=MODEL_BUDGET, work_dir=work,
                        ideas_only=is_idea, image_output=work / "images",
                    ))
                    receipt["session_id"] = pi.session_id
                    for turn in range(1, (2 if repair_allowed else 1) + 1):
                        if loop.time() >= deadline:
                            raise ValueError("Исчерпано общее время Pi для попытки; новый ход не отправлен.")
                        receipt.update(phase="pi", turns_started=turn)
                        _record(record_path, receipt)
                        try:
                            async with asyncio.timeout_at(deadline):
                                answer = await pi.ask(prompt)
                        except TimeoutError as error:
                            raise ValueError("Pi не завершил работу за 20 минут.") from error
                        finally:
                            receipt["pi_finished"] = time.time()
                        receipt.update(phase="validate", turns_confirmed=turn)
                        _record(record_path, receipt)
                        if not repair_allowed or turn == 2:
                            await session.aclose()
                        try:
                            result = _checked(parse_result, _ENVELOPE_ERRORS, "result.json", answer, work, kind, mode)
                            if not is_idea and "reply" not in result:
                                receipt["phase"] = "export"
                                _record(record_path, receipt)
                                check = stage if turn == 1 else stage / "recheck"
                                if turn != 1:
                                    check.mkdir(mode=0o700)
                                result = await _offload(self._stage, job, work, check, stage / "base-media",
                                                        result, sources, previous, context["attachments"])
                            if requires_edit and not isinstance(result, _Prepared):
                                raise _AuthorRejection("Исправление материала не подтверждено.", "result.json")
                            break
                        except _AuthorRejection as error:
                            receipt.setdefault("rejections", []).append({"turn": turn, "file": error.filename})
                            if not repair_allowed or turn == 2:
                                if turn == 2:
                                    receipt["source_manifest"] = await _offload(_manifest, work / "source")
                                raise
                            requires_edit = receipt["phase"] == "export"
                            prompt = (
                                f"Локальная проверка текущей работы отказала: {error}\n"
                                f"Исправь этот дефект в существующем {work}/source или в структуре результата. "
                                "Сохрани замысел и остальные материалы. Это последний ход той же попытки. "
                                "Проверь исправление тем же способом, что в брифе. Если есть result.json, "
                                "обнови его: он имеет приоритет над ответом. Верни исправленный результат."
                            )
                if isinstance(result, _Prepared):
                    receipt["phase"] = "publish"
                    _record(record_path, receipt)
                    result = await _offload(self._publish, key, attempt, result)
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

    def _stage(self, job: dict, work: Path, stage: Path, base_media: Path,
               result: dict, old_hashes: dict, previous: dict | None, originals: list) -> dict | _Prepared:
        mode = job["mode"]
        title, description = result["title"], result["description"]
        times = result.get("times", [])
        if job["kind"] == "creative" and mode == "carousel" and len(times) != len(job["idea"]["steps"]):
            raise _AuthorRejection("Количество карточек не совпадает с заказанным сценарием.", "result.json")
        source = work / "source"
        hashes = _checked(inventory, _TREE_ERRORS, "source", source)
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
                shutil.copyfile(base_media / name, ready / name)
        else:
            unpack(archive, stage / "export")
            _checked(validate_dependencies, _DEPENDENCY_ERRORS, "source/index.html", stage / "export/source")
            try:
                _render_files(stage / "export/source", ready, mode, times)
            except ValueError as exc:
                if len(exc.args) != 1 or not isinstance(exc.args[0], CompositionDiagnostic):
                    raise
                finding = exc.args[0]
                raise _AuthorRejection(finding.repair_detail, f"source/{finding.source_file}") from exc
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
        return _Prepared(title, description, tuple(ready / name for name in names), archive)

    def _publish(self, key: str, attempt: str, prepared: _Prepared) -> dict:
        prefix = f"attempts/{key}/{attempt}"
        files = [self.objects.put(path, f"{prefix}/files/{i}", path.name)
                 for i, path in enumerate(prepared.files, 1)]
        src = self.objects.put(prepared.archive, f"{prefix}/source", "source.zip")
        return {"title": prepared.title, "description": prepared.description, "files": files, "source": src}
