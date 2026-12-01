"""The content request aggregate and its guarded, one-attempt lifecycle."""

from datetime import datetime
from uuid import UUID

from creation.domain.exceptions import ConflictError, DomainError, NotFoundError
from creation.domain.value_objects import Brief, CreationResult, Mode, RequestStatus


class ContentRequest:
    """One accepted brief and its single creation attempt.

    Terminal requests cannot be restarted or overwritten. A repeated submission
    can only read the existing request when its entire brief is identical.
    """

    def __init__(
        self,
        id: UUID,
        brief: Brief,
        started: datetime,
        *,
        status: RequestStatus = RequestStatus.RUNNING,
        finished: datetime | None = None,
        answer: str = "",
        files: tuple[str, ...] = (),
    ) -> None:
        if not isinstance(id, UUID) or not isinstance(brief, Brief):
            raise DomainError("Недопустимый запрос.")
        self._require_time(started)
        if finished is not None:
            self._require_time(finished)
        try:
            status = RequestStatus(status)
        except (ValueError, TypeError) as error:
            raise DomainError("Недопустимое состояние запроса.") from error
        if status is RequestStatus.RUNNING:
            if finished is not None or answer or files:
                raise DomainError("Незавершённый запрос не может содержать готовый результат.")
        elif finished is None:
            raise DomainError("У завершённого запроса должно быть время окончания.")
        elif status is RequestStatus.DONE:
            self._validate_result(brief, CreationResult(answer, files))
        elif not isinstance(answer, str) or not answer.strip() or files:
            raise DomainError("Ошибка запроса должна содержать причину, а не готовые файлы.")
        self._id = id
        self._brief = brief
        self._started = started
        self._status = status
        self._finished = finished
        self._answer = answer
        self._files = tuple(files)

    @property
    def id(self) -> UUID:
        """The client-supplied idempotency identity."""
        return self._id

    @property
    def brief(self) -> Brief:
        """The immutable brief accepted for this identity."""
        return self._brief

    @property
    def started(self) -> datetime:
        """The aware time when the request was accepted."""
        return self._started

    @property
    def finished(self) -> datetime | None:
        """The aware terminal time, if the attempt has ended."""
        return self._finished

    @property
    def status(self) -> RequestStatus:
        """The current attempt state."""
        return self._status

    @property
    def answer(self) -> str:
        """The response or an honest explanation of failure."""
        return self._answer

    @property
    def files(self) -> tuple[str, ...]:
        """The immutable allowlist of verified downloadable artifacts."""
        return self._files

    def assert_same_brief(self, brief: Brief) -> None:
        """Allow an idempotent replay only for an identical complete brief."""
        if self._brief != brief:
            raise ConflictError(
                "Этот идентификатор уже использован с другим текстом или вложениями."
            )

    def complete(self, answer: str, files: tuple[str, ...], now: datetime) -> None:
        """Accept a nonempty result, requiring a verified MP4 in video mode."""
        self._require_running()
        self._require_time(now)
        result = CreationResult(answer, files)
        self._validate_result(self._brief, result)
        self._answer = result.answer
        self._files = result.files
        self._finished = now
        self._status = RequestStatus.DONE

    def fail(self, reason: str, now: datetime) -> None:
        """Close a running attempt without exposing unverified partial files."""
        self._require_running()
        self._require_time(now)
        if not isinstance(reason, str) or not reason.strip():
            raise DomainError("Укажите причину неудачи.")
        self._answer = reason
        self._files = ()
        self._finished = now
        self._status = RequestStatus.FAILED

    def require_artifact(self, name: str) -> None:
        """Require that a file belongs to this completed result."""
        if self._status is not RequestStatus.DONE or name not in self._files:
            raise NotFoundError("Файл не найден.")

    def _require_running(self) -> None:
        if self._status is not RequestStatus.RUNNING:
            raise ConflictError("Этот запрос уже завершён и не будет выполняться повторно.")

    @staticmethod
    def _require_time(value: datetime) -> None:
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise DomainError("Время запроса должно содержать часовой пояс.")

    @staticmethod
    def _validate_result(brief: Brief, result: CreationResult) -> None:
        if brief.mode is Mode.VIDEO and not result.has_video:
            raise DomainError("Pi не создал итоговый файл MP4.")
        if brief.mode is Mode.CAROUSEL and not any(
            name.lower().endswith(".png") and name[:-4].isascii() and name[:-4].isdigit()
            for name in result.files
        ):
            raise DomainError("Pi не создал PNG-карточки карусели.")
