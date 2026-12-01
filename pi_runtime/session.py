"""Drive one Pi CLI process using its LF-delimited RPC protocol."""

import asyncio
import base64
import json
import math
import os
import re
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, nullcontext, suppress
from pathlib import Path
from uuid import uuid4

_PROVIDER = "openai-codex"
_MAX_FRAME = 16 * 1024 * 1024
_LEVELS = {"off", "minimal", "low", "medium", "high", "xhigh", "max"}
_PROJECT = Path(__file__).resolve().parents[1]


class PiError(RuntimeError):
    """Pi failed to start, acknowledge a command, or finish a turn."""


class PiSession:
    """One conversation; use open_pi_session() to manage its lifetime."""

    def __init__(self, process: asyncio.subprocess.Process, model: str, timeout: float):
        self._process = process
        self._model = model
        self._timeout = timeout
        self._busy = False
        self._closed = False
        self.session_id = ""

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
        try:
            line = await self._process.stdout.readline()
            if not line.endswith(b"\n"):
                raise PiError("Pi завершился до получения полного ответа RPC.")
            record = json.loads(line.decode("utf-8"))
        except (ValueError, UnicodeError, RecursionError):
            raise PiError("Некорректная запись в потоке Pi RPC.") from None
        if not isinstance(record, dict) or not isinstance(record.get("type"), str):
            raise PiError("Неизвестный формат события Pi RPC.")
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
            raise PiError(f"Pi не подтвердил команду {command}.")
        return record["data"]

    async def _handshake(self, thinking: str) -> None:
        identity = await self._send("get_state")
        while (record := await self._read())["type"] != "response":
            pass
        state = self._ack(record, identity, "get_state")
        model = state.get("model")
        if not isinstance(model, dict) or (
            model.get("provider"), model.get("id"), state.get("thinkingLevel")
        ) != (_PROVIDER, self._model, thinking):
            raise PiError("Pi не подтвердил запрошенную модель Codex и режим рассуждения.")
        if not isinstance(state.get("sessionId"), str) or not state["sessionId"]:
            raise PiError("Pi не вернул идентификатор диалога.")
        self.session_id = state["sessionId"]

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
                                final = message
                        case "agent_settled":
                            if record.get("aborted") is not False:
                                raise PiError("Ход Pi был прерван.")
                            settled = True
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
                          project_tools: bool = True, image_output: Path | None = None) -> AsyncIterator[PiSession]:
    """Open a trusted studio agent, or a text-only session for comparisons."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", model) or thinking not in _LEVELS:
        raise ValueError("Нужен точный ID модели Pi и допустимый режим рассуждения.")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Таймаут должен быть конечным положительным числом.")
    env = {key: os.environ[key] for key in ("HOME", "PATH", "LANG") if key in os.environ}
    if project_tools:
        if image_output is not None:
            env["PI_STUDIO_IMAGE_DIR"] = str(image_output.resolve())
        flags = ["--approve", "--no-mcp", "--no-extensions", "--no-context-files", "--no-session",
                 "--append-system-prompt", str(_PROJECT / ".pi/APPEND_SYSTEM.md")]
        for extension in ("local-tools", "studio", "web"):
            flags.extend(["-e", str(_PROJECT / ".pi/extensions" / f"{extension}.ts")])
        flags.extend(["--tools", "read,write,edit,ls,grep,find,bash,websearch,webfetch,question,image_generate"])
        workspace = nullcontext(_PROJECT)
    else:
        flags = ["--no-approve", "--no-session", "--no-tools", "--no-mcp", "--no-extensions",
                 "--no-skills", "--no-themes", "--no-prompt-templates", "--no-context-files"]
        workspace = tempfile.TemporaryDirectory(prefix="studio-pi-")
    with workspace as directory:
        try:
            process = await asyncio.create_subprocess_exec(
                "pi", "--mode", "rpc", "--offline", *flags,
                "--provider", _PROVIDER, "--model", model, "--thinking", thinking,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=_MAX_FRAME, cwd=directory, env=env,
            )
        except OSError as error:
            raise PiError("Не удалось запустить установленный Pi CLI.") from error
        session = PiSession(process, model, timeout)
        try:
            async with asyncio.timeout(timeout):
                await session._handshake(thinking)
            yield session
        finally:
            await session._close()
