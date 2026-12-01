"""Use cases for accepting, reading, and executing one creation attempt."""

import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, TypeVar
from uuid import UUID

from creation.application.exceptions import AuthorError
from creation.application.outbound_services import Author, WorkspacePort
from creation.application.unit_of_work import UnitOfWorkFactory
from creation.domain.entities import ContentRequest
from creation.domain.exceptions import (
    ConflictError,
    DomainError,
    InputTooLargeError,
    InvalidAttachmentError,
    NotFoundError,
)
from creation.domain.value_objects import Attachment, Brief, Mode

LOG = logging.getLogger(__name__)
AUTHOR_TIMEOUT_SECONDS = 1200
RESTART_REASON = "Сервер перезапустился во время работы. Запрос не повторялся."
T = TypeVar("T")


async def _finish_on_cancellation(operation: Awaitable[T]) -> T:
    """Finish a short atomic operation before propagating caller cancellation."""
    task = asyncio.ensure_future(operation)
    cancelled = False
    while True:
        try:
            result = await asyncio.shield(task)
            break
        except asyncio.CancelledError:
            if task.cancelled():
                raise
            cancelled = True
    if cancelled:
        raise asyncio.CancelledError
    return result


class ContentRequestService:
    """Orchestrate the one-request-to-one-result creation workflow.

    The admission lock covers filesystem preparation, commit, and scheduling.
    No transaction remains open while the author performs generation.
    """

    def __init__(
        self,
        unit_of_work: UnitOfWorkFactory,
        workspace: WorkspacePort,
        author: Author,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._workspace = workspace
        self._author = author
        self._clock = clock or (lambda: datetime.now(UTC))
        self._admission_lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._closing = False

    async def submit_request(
        self,
        key: UUID,
        text: str,
        mode: Mode = Mode.AUTO,
        attachments: tuple[Attachment, ...] = (),
        stage: Path | None = None,
    ) -> ContentRequest:
        """Accept or replay a request without repeating accepted generation.

        Raises:
            InvalidBriefError: If the brief is empty or malformed.
            ConflictError: If this identity differs or another attempt is active.
        """
        brief = Brief(text, mode, attachments)
        return await _finish_on_cancellation(self._accept(key, brief, stage))

    async def submit_with_files(
        self,
        key: UUID,
        text: str,
        mode: Mode,
        files: list[tuple[str, BinaryIO]],
    ) -> ContentRequest:
        """Stage exact uploaded bytes, then accept the complete request.

        Raises:
            InvalidAttachmentError: If names or attachments are invalid.
            InputTooLargeError: If the combined upload exceeds the allowance.
            ConflictError: If the identity or active attempt conflicts.
        """
        brief = Brief(text, mode)
        if not files:
            raise InvalidAttachmentError("Выберите файлы для вложения.")
        return await _finish_on_cancellation(self._submit_files(key, brief, files))

    async def get_request(self, key: UUID) -> ContentRequest:
        """Read an existing request without touching generation.

        Raises:
            NotFoundError: If the request has never been accepted.
        """
        async with self._unit_of_work() as unit:
            request = await unit.requests.find_by_id(key)
            if request is None:
                raise NotFoundError("Запрос не найден.")
            return request

    async def list_requests(self) -> list[ContentRequest]:
        """Read the newest one hundred requests, including failed attempts."""
        async with self._unit_of_work() as unit:
            return await unit.requests.find_recent(limit=100)

    async def get_caption(self, request: ContentRequest) -> str | None:
        """Read only the persisted result's allowlisted, bounded caption."""
        try:
            return await asyncio.to_thread(
                self._workspace.caption, request.id, request.files,
            )
        except (OSError, ValueError):
            return None

    async def get_artifact(self, key: UUID, name: str) -> Path:
        """Authorize and resolve a result file without exposing partial output.

        Raises:
            NotFoundError: If the request, allowlisted file, or safe path is absent.
        """
        request = await self.get_request(key)
        request.require_artifact(name)
        try:
            return await asyncio.to_thread(self._workspace.artifact, key, name)
        except FileNotFoundError as error:
            raise NotFoundError("Файл не найден.") from error

    async def recover_interrupted_requests(self, reason: str = RESTART_REASON) -> None:
        """Close persisted running attempts; never restart the author."""
        async with self._unit_of_work() as unit:
            interrupted = await unit.requests.find_running()
        for request in interrupted:
            request.fail(reason, self._clock())
            await self._persist(request)

    async def shutdown(self) -> None:
        """Stop the author and record cancellation before releasing the store."""
        async with self._admission_lock:
            self._closing = True
            task = self._task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        # A task cancelled before its coroutine starts cannot write its own failure.
        await self.recover_interrupted_requests("Работа остановлена.")

    async def _submit_files(
        self,
        key: UUID,
        brief: Brief,
        files: list[tuple[str, BinaryIO]],
    ) -> ContentRequest:
        manager = self._workspace.stage(files)
        try:
            attachments, stage = await asyncio.to_thread(manager.__enter__)
        except OverflowError as error:
            raise InputTooLargeError("Суммарный размер вложений больше 32 МиБ.") from error
        except ValueError as error:
            raise InvalidAttachmentError(str(error) or "Недопустимое вложение.") from error
        try:
            return await self._accept(
                key, Brief(brief.text, brief.mode, attachments), stage,
            )
        finally:
            await asyncio.to_thread(manager.__exit__, *sys.exc_info())

    async def _accept(self, key: UUID, brief: Brief, stage: Path | None) -> ContentRequest:
        async with self._admission_lock:
            if self._closing:
                raise ConflictError("Сервер завершает работу. Запрос не был принят.")
            async with self._unit_of_work() as unit:
                existing = await unit.requests.find_by_id(key)
                if existing is not None:
                    existing.assert_same_brief(brief)
                    return existing
                if (
                    self._task is not None and not self._task.done()
                ) or await unit.requests.find_running():
                    raise ConflictError("Pi ещё работает над предыдущим запросом.")
                request = ContentRequest(key, brief, self._clock())
                await asyncio.to_thread(self._workspace.prepare, key, stage)
                try:
                    request = await unit.requests.save(request)
                    await unit.commit()
                except BaseException:
                    await unit.rollback()
                    await asyncio.to_thread(self._workspace.discard, key)
                    raise
                self._task = asyncio.create_task(
                    self._generate(key), name=f"creation-{key}",
                )
                self._task.add_done_callback(self._observe_generation)
                return request

    async def _generate(self, key: UUID) -> None:
        request = await self.get_request(key)
        answer = ""
        try:
            answer, files = await asyncio.wait_for(
                self._author.generate(request), timeout=AUTHOR_TIMEOUT_SECONDS,
            )
            request.complete(answer, files, self._clock())
        except asyncio.CancelledError:
            request.fail("Работа остановлена.", self._clock())
            await _finish_on_cancellation(self._persist(request))
            raise
        except TimeoutError:
            request.fail("За 20 минут Pi не завершил ответ.", self._clock())
        except (AuthorError, ValueError) as error:
            reason = str(error)
            request.fail(
                reason if reason.strip() else "Не удалось завершить подготовку результата.",
                self._clock(),
            )
        except DomainError as error:
            reason = str(error) or "Не удалось проверить результат Pi."
            if answer:
                reason += f"\n\nОтвет Pi:\n{answer}"
            request.fail(reason, self._clock())
        except Exception:
            LOG.exception("Content request %s failed", request.id)
            request.fail(
                (answer + "\n\nНе удалось завершить подготовку результата.").strip(),
                self._clock(),
            )
        await self._persist(request)

    async def _persist(self, request: ContentRequest) -> None:
        async with self._unit_of_work() as unit:
            await unit.requests.save(request)
            await unit.commit()

    @staticmethod
    def _observe_generation(task: asyncio.Task[None]) -> None:
        if not task.cancelled() and (error := task.exception()) is not None:
            LOG.error(
                "Could not persist creation outcome",
                exc_info=(type(error), error, error.__traceback__),
            )
