"""Drive one Pi CLI process using its LF-delimited RPC protocol."""

import asyncio
import base64
import json
import math
import os
import re
import tempfile
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext, suppress
from pathlib import Path
from uuid import uuid4

import ijson

from .provider_error import describe, diagnose

_PROVIDER = "openai-codex"
_MAX_FRAME = 32 * 1024 * 1024
_MAX_HISTORY = 256 * 1024 * 1024
_HISTORY = re.compile(rb"^\{\s*\"type\"\s*:\s*\"agent_end\"\s*,\s*\"messages\"\s*:\s*\[")
_LEVELS = {"off", "minimal", "low", "medium", "high", "xhigh", "max"}
_PROJECT = Path(__file__).resolve().parents[1]


class PiError(RuntimeError):
    """Pi failed to start, acknowledge a command, or finish a turn."""

    def __init__(self, message: str, diagnostic: dict | None = None):
        super().__init__(message)
        self.diagnostic = diagnostic


def _failure(reason: object, default: str) -> PiError:
    """Map known provider failures to safe, actionable operator messages."""
    info = diagnose(reason)
    return PiError(describe(info, default), info if info["category"] != "unknown" else None)


@ijson.coroutine
def _discard_history():
    """Validate the redundant agent_end history without retaining message objects."""
    depth = 0
    fields = set()
    while True:
        event, value = yield
        if event in {"start_map", "start_array"}:
            depth += 1
            if depth > 256:
                raise PiError("Слишком глубокая вложенность Pi RPC.")
        elif event in {"end_map", "end_array"}:
            depth -= 1
        elif depth == 1 and event == "map_key":
            if value in fields or len(fields) >= 64 or len(value) > 256:
                raise PiError("Некорректные поля истории Pi RPC.")
            fields.add(value)


class PiSession:
    """One conversation; use open_pi_session() to manage its lifetime."""

    def __init__(self, process: asyncio.subprocess.Process, model: str, timeout: float,
                 reference_log: Path | None = None, provider_log: Path | None = None):
        self._process = process
        self._model = model
        self._timeout = timeout
        self._busy = False
        self._reference_log = reference_log
        self._provider_log = provider_log
        self._responses = 0
        self._closed = False
        self.session_id = ""
        self.rpc = {"last": "", "bytes": 0, "max_history": 0}

    def _provider_failure(self, reason: object, stop: str) -> PiError:
        """Associate transport facts only with the matching failed assistant response."""
        status = delay = code = None
        if self._provider_log:
            with suppress(OSError, ValueError, TypeError, KeyError):
                record = json.loads(self._provider_log.read_bytes())
                if record["request"] == self._responses:
                    code = record.get("code")
                    if type(record.get("status")) is int and 400 <= record["status"] <= 599:
                        status = record["status"]
                    if type(record.get("retry")) is int:
                        delay = record["retry"]
        info = diagnose(reason, status=status, retry_seconds=delay, code=code)
        if info["category"] == "unknown" and stop in {"length", "aborted"}:
            info["category"] = stop
        info.update(request=self._responses, stop=stop)
        return PiError(describe(info), info)

    async def _send(self, command: str, **fields) -> str:
        identity = uuid4().hex
        wire = json.dumps({"id": identity, "type": command, **fields}, ensure_ascii=False)
        assert self._process.stdin is not None
        try:
            self._process.stdin.write(wire.encode() + b"\n")
            await self._process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            raise PiError("Pi закрыл канал RPC.") from None
        return identity

    async def _read(self) -> dict:
        assert self._process.stdout is not None
        stream = self._process.stdout
        frame = bytearray()
        history = None
        self.rpc["bytes"] = 0
        try:
            while True:
                try:
                    chunk = await stream.readuntil(b"\n")
                except asyncio.LimitOverrunError as exc:
                    chunk = await stream.readexactly(exc.consumed)
                if not self.rpc["bytes"] and _HISTORY.match(chunk):
                    history = ijson.basic_parse_coro(_discard_history())
                self.rpc["bytes"] += len(chunk)
                if self.rpc["bytes"] > (_MAX_HISTORY if history else _MAX_FRAME):
                    raise PiError(f"Превышен размер события Pi RPC: {self.rpc['bytes']} байт.")
                if history:
                    history.send(chunk)
                else:
                    frame.extend(chunk)
                if chunk.endswith(b"\n"):
                    break
            if history:
                history.close()
                self.rpc["max_history"] = max(self.rpc["max_history"], self.rpc["bytes"])
                record = {"type": "agent_end"}
            else:
                record = json.loads(frame.decode("utf-8"))
        except asyncio.IncompleteReadError as exc:
            if exc.partial or self.rpc["bytes"]:
                raise PiError("Оборвано сообщение Pi RPC.") from None
            raise PiError("Pi завершился до получения полного ответа RPC.") from None
        except UnicodeError:
            raise PiError("Ошибка кодировки UTF-8 в Pi RPC.") from None
        except (ijson.JSONError, ValueError, RecursionError):
            raise PiError(f"Повреждён JSON Pi RPC ({self.rpc['bytes']} байт).") from None
        if not isinstance(record, dict) or not isinstance(record.get("type"), str):
            raise PiError("Неизвестный формат события Pi RPC.")
        self.rpc["last"] = record["type"][:60]
        if record["type"] == "extension_ui_request" and record.get("method") not in {
            "notify", "setStatus", "setWidget", "setTitle", "set_editor_text",
        }:
            raise PiError("Pi запросил интерактивное действие в фоновом режиме.")
        return record

    @staticmethod
    def _ack(record: dict, identity: str, command: str) -> dict:
        if record.get("id") != identity or record.get("command") != command:
            raise PiError("Ответ Pi не соответствует отправленной команде.")
        if record.get("success") is not True or not isinstance(record.get("data"), dict):
            raise _failure(record.get("error"), f"Pi не подтвердил команду {command}.")
        return record["data"]

    async def _handshake(self, thinking: str) -> None:
        identity = await self._send("get_state")
        while (record := await self._read())["type"] != "response":
            pass
        state = self._ack(record, identity, "get_state")
        model = state.get("model")
        if not isinstance(model, dict):
            raise PiError("Pi не сообщил выбранную модель. Проверьте модель и вход /login в терминале Pi исполнителя.")
        if (
            model.get("provider"), model.get("id"), state.get("thinkingLevel")
        ) != (_PROVIDER, self._model, thinking):
            raise PiError("Pi не подтвердил запрошенную модель Codex и режим рассуждения.")
        if not isinstance(state.get("sessionId"), str) or not state["sessionId"]:
            raise PiError("Pi не вернул идентификатор диалога.")
        self.session_id = state["sessionId"]

    def _record_reference(self, record: dict) -> None:
        """Append one observed call boundary without copying the media payload."""
        if self._reference_log is None:
            return
        event = {"time": time.time(), "session_id": self.session_id, "call_id": record["toolCallId"]}
        if record["type"] == "tool_execution_start":
            args = record["args"]
            action = args.get("action")
            event.update(status="started", action=action)
            if action in {"search", "web_search", "profile"}:
                event.update(query=args.get("input"), format="web" if action == "web_search" else args.get("format", "p"))
                event.update(region=args.get("region", "auto"), page=args.get("page", 1))
            elif action in {"view", "web_read", "inspect", "select"}:
                url = str(args.get("input", "")).partition("?")[0].partition("#")[0]
                event.update(url=url, start=args.get("start", 1))
                if action == "inspect":
                    event["question"] = args.get("question")
                if action == "view" and "at" in args:
                    event["at"] = args["at"]
        elif record.get("isError"):
            event.update(status="failed", error="tool_execution_error")
        else:
            details = record["result"].get("details") or {}
            event.update(details.get("audit") or {"status": "unconfirmed"})
        with self._reference_log.open("a", encoding="utf-8") as file:
            file.write(json.dumps(event, ensure_ascii=False) + "\n")

    async def ask(self, text: str, *, png: bytes | None = None) -> str:
        """Send a turn, optionally with one PNG, and return completed assistant text."""
        if self._closed or self._busy:
            raise PiError("Диалог Pi закрыт или уже обрабатывает сообщение.")
        if not isinstance(text, str) or not text.strip() or len(text.encode()) > 256 * 1024:
            raise ValueError("Нужен непустой текст до 256 КиБ.")
        fields = {}
        if png is not None:
            if not isinstance(png, bytes) or not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) > 8 * 1024 * 1024:
                raise ValueError("Референс должен быть PNG размером до 8 МиБ.")
            fields["images"] = [{"type": "image", "mimeType": "image/png", "data": base64.b64encode(png).decode("ascii")}]
        self._busy = True
        try:
            async with asyncio.timeout(self._timeout):
                identity = await self._send("prompt", message=text, **fields)
                accepted = settled = False
                final = None
                while not (accepted and settled):
                    record = await self._read()
                    match record["type"]:
                        case "response":
                            ack = self._ack(record, identity, "prompt")
                            if ack.get("disposition") != "started":
                                raise PiError("Pi не начал отдельный ход по этому сообщению.")
                            accepted = True
                        case "message_end":
                            message = record.get("message")
                            if isinstance(message, dict) and message.get("role") == "assistant":
                                self._responses += 1
                                final = message
                        case "tool_execution_start" | "tool_execution_end" if record.get("toolName") == "instagram_reference":
                            self._record_reference(record)
                        case "tool_execution_end" if record.get("toolName") == "image_generate" and record.get("isError"):
                            diagnostic = str(record.get("result", ""))
                            if "codex login" in diagnostic:
                                raise PiError("Для иллюстрации нужен вход Codex через ChatGPT: codex login --device-auth. "
                                              "На сервере: docker compose run --rm --no-deps worker codex login --device-auth.")
                            if "лимит Codex" in diagnostic:
                                raise PiError("Достигнут лимит Codex. После сброса повторите эту позицию вручную.")
                            for code, detail in {
                                "IMAGE_SERVER_CONFIG": "Для Codex нужен изолированный профиль студии",
                                "IMAGE_SERVER_PROTOCOL": "Не подтверждён ответ Codex App Server",
                                "IMAGE_SERVER_CLOSED": "Связь с Codex App Server прервалась",
                                "IMAGE_SERVER_TIMEOUT": "Истекло время ожидания Codex App Server",
                                "IMAGE_SERVER_BUSY": "Сервис Codex перегружен",
                                "IMAGE_CANCELLED": "Запрос иллюстрации прерван",
                                "IMAGE_TURN_FAILED": "Codex не завершил ход",
                                "IMAGE_TOOL_NOT_CALLED": "Codex завершил ход без события генерации изображения",
                                "IMAGE_OUTPUT_MISSING": "Генерация завершена, но Codex не передал PNG",
                                "IMAGE_OUTPUT_INVALID": "Codex вернул повреждённый или недопустимый PNG",
                                "IMAGE_OUTPUT_AMBIGUOUS": "Не найден единственный новый PNG диалога Codex",
                                "IMAGE_TOOL_FAILED": "Codex сообщил об ошибке генерации",
                                "IMAGE_IO_ERROR": "Ошибка чтения или сохранения иллюстрации",
                                "IMAGE_REPAIR_BLOCKED": "Создание иллюстрации при коррекции запрещено",
                            }.items():
                                if code in diagnostic:
                                    raise PiError(f"{detail} ({code}). Повторной отправки не было.")
                            raise PiError("Codex не создал запрошенную иллюстрацию. Повторной отправки не было.")
                        case "agent_settled":
                            if record.get("aborted") is not False:
                                if final and final.get("stopReason") in {"error", "aborted"}:
                                    raise self._provider_failure(final.get("errorMessage"), final["stopReason"])
                                raise PiError("Ход Pi был прерван.")
                            settled = True
                        case "auto_retry_start":
                            if final and final.get("stopReason") == "error":
                                raise self._provider_failure(final.get("errorMessage") or record.get("errorMessage"), "error")
                            raise _failure(record.get("errorMessage"), "Повтор хода Pi остановлен. Повторите вручную.")
                if final and final.get("stopReason") in {"error", "aborted", "length"}:
                    raise self._provider_failure(final.get("errorMessage"), final["stopReason"])
                if not final or final.get("stopReason") != "stop":
                    raise PiError("Pi не вернул завершённый ответ модели.")
                if (final.get("provider"), final.get("model")) != (_PROVIDER, self._model):
                    raise PiError("Ответ Pi получен от другой модели.")
                blocks = final.get("content")
                if not isinstance(blocks, list):
                    raise PiError("Некорректное содержимое ответа Pi.")
                result = "".join(b["text"] for b in blocks if isinstance(b, dict) and b.get("type") == "text" and isinstance(b.get("text"), str))
                if not result.strip():
                    raise PiError("В ответе Pi нет текста.")
                return result
        except BaseException:
            # A late event cannot safely be attributed to a subsequent turn.
            self._invalidate()
            raise
        finally:
            self._busy = False

    def _invalidate(self) -> None:
        self._closed = True
        if self._process.returncode is None:
            with suppress(ProcessLookupError):
                # Let Pi dispose its tools and terminate tracked bash children.
                self._process.terminate()

    async def _close(self) -> None:
        if self._busy:
            self._invalidate()
        self._closed = True
        assert self._process.stdin is not None
        self._process.stdin.close()
        try:
            async with asyncio.timeout(3):
                await self._process.wait()
        except TimeoutError:
            with suppress(ProcessLookupError):
                self._process.kill()
            # Drain any buffered records after killing a backpressured writer.
            await self._process.communicate()


@asynccontextmanager
async def open_pi_session(*, model: str, thinking: str = "high", timeout: float = 120,
                          project_tools: bool = True, image_output: Path | None = None,
                          work_dir: Path | None = None, ideas_only: bool = False,
                          instagram_references: bool = False, reference_log: Path | None = None,
                          research_dir: Path | None = None, research_slot: int = 1,
                          trace_log: Path | None = None, mode: str | None = None) -> AsyncIterator[PiSession]:
    """Open a trusted studio agent, or a text-only session for comparisons."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", model) or thinking not in _LEVELS:
        raise ValueError("Нужен точный ID модели Pi и допустимый режим рассуждения.")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Таймаут должен быть конечным положительным числом.")
    env = {key: os.environ[key] for key in ("HOME", "PATH", "LANG") if key in os.environ}
    if project_tools:
        if work_dir is not None:
            if not work_dir.is_dir() or work_dir.resolve() != work_dir:
                raise ValueError("Рабочая папка попытки недоступна.")
            if image_output is not None and image_output.resolve().parent != work_dir:
                raise ValueError("Каталог изображений не принадлежит попытке.")
            env["PI_STUDIO_WORK_DIR"] = str(work_dir)
            if mode:
                env["PI_STUDIO_MODE"] = mode
        if "PI_RENDER_SLOTS" in os.environ:
            env["PI_RENDER_SLOTS"] = os.environ["PI_RENDER_SLOTS"]
        if image_output is not None:
            env["PI_STUDIO_IMAGE_DIR"] = str(image_output.resolve())
            if os.environ.get("PI_EPHEMERAL_CODEX_IMAGES") == "1":
                env["PI_EPHEMERAL_CODEX_IMAGES"] = "1"
        system = "pi_runtime/idea_system.md" if ideas_only and research_dir else ".pi/APPEND_SYSTEM.md"
        flags = ["--approve", "--no-mcp", "--no-extensions", "--no-context-files", "--no-session",
                 "--append-system-prompt", str(_PROJECT / system)]
        for extension in ("local-tools", "studio"):
            flags.extend(["-e", str(_PROJECT / ".pi/extensions" / f"{extension}.ts")])
        if work_dir is not None:
            flags.extend(["--no-skills", "--no-prompt-templates"])
        tools = "read,ls" if ideas_only else "read,write,edit,ls,bash,image_generate"
        if not ideas_only and work_dir is not None:
            tools += ",validate_composition"
        if instagram_references and ideas_only and work_dir is not None:
            env["PI_STUDIO_INSTAGRAM_REFERENCES"] = "1"
            if research_dir is not None:
                env.update(PI_IDEA_REFERENCE_GROUP=str(research_dir), PI_IDEA_REFERENCE_SLOT=str(research_slot))
            flags.extend(["-e", str(_PROJECT / ".pi/extensions/instagram-reference.ts")])
            tools += ",instagram_reference"
        if trace_log is not None and work_dir is not None:
            env["PI_STUDIO_TRACE_LOG"] = str(trace_log)
            flags.extend(["-e", str(_PROJECT / ".pi/extensions/tracing.ts")])
        flags.extend(["--tools", tools])
        if ideas_only:
            env["PI_STUDIO_IDEAS_ONLY"] = "1"
        workspace = nullcontext(_PROJECT)
    else:
        flags = ["--no-approve", "--no-session", "--no-tools", "--no-mcp", "--no-extensions",
                 "--no-skills", "--no-themes", "--no-prompt-templates", "--no-context-files"]
        workspace = tempfile.TemporaryDirectory(prefix="studio-pi-")
    fence = tempfile.TemporaryDirectory(prefix="studio-pi-fence-") if work_dir is not None else nullcontext()
    with workspace as directory, fence as private:
        if private:
            private_root = Path(private)
            directory = private_root / "studio"
            settings = directory / ".pi"
            settings.mkdir(mode=0o700, parents=True)
            (settings / "settings.json").write_bytes((_PROJECT / ".pi/settings.json").read_bytes())
            for name in (".venv", "pi_runtime", "brand_assets", "content_skills"):
                (directory / name).symlink_to(_PROJECT / name)
            (private_root / "zoouslugi_ai_rules").symlink_to(_PROJECT.parent / "zoouslugi_ai_rules")
            env.update(PI_STUDIO_PROJECT=str(_PROJECT), PI_STUDIO_FENCE_READY=str(private_root / "ready"))
        try:
            process = await asyncio.create_subprocess_exec(
                "pi", "--mode", "rpc", "--offline", *flags,
                "--provider", _PROVIDER, "--model", model, "--thinking", thinking,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=64 * 1024, cwd=directory, env=env,
            )
        except OSError as error:
            raise PiError("Не удалось запустить установленный Pi CLI.") from error
        session = PiSession(process, model, timeout, reference_log, Path(private) / "ready.provider" if private else None)
        try:
            async with asyncio.timeout(timeout):
                await session._handshake(thinking)
            if private and not (Path(private) / "ready").is_file():
                raise PiError("Pi не подтвердил загрузку изоляции инструментов. Запрос модели не отправлен.")
            yield session
        finally:
            await session._close()
