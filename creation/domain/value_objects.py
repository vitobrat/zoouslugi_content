"""Immutable briefs, attachments, and verified creation results."""

import re
from dataclasses import dataclass
from enum import Enum

from creation.domain.exceptions import (
    DomainError,
    InputTooLargeError,
    InvalidAttachmentError,
    InvalidBriefError,
)

MAX_ATTACHMENTS = 8
MAX_INPUT_BYTES = 32 * 1024 * 1024
MAX_BRIEF_LENGTH = 32000
RESULT_SUFFIXES = frozenset({
    ".png", ".jpg", ".jpeg", ".webp", ".txt", ".pdf", ".zip", ".mp4", ".md",
})


class Mode(str, Enum):
    """The requested format, including automatic selection for legacy briefs."""

    AUTO = "auto"
    CAROUSEL = "carousel"
    VIDEO = "video"


class RequestStatus(str, Enum):
    """The complete lifecycle of one non-repeating creation attempt."""

    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


def is_safe_filename(name: str) -> bool:
    """Return whether a name identifies one portable basename."""
    return (
        isinstance(name, str)
        and bool(name)
        and len(name) <= 255
        and name not in {".", ".."}
        and "/" not in name
        and "\\" not in name
        and all(character.isprintable() for character in name)
    )


@dataclass(frozen=True, slots=True)
class Attachment:
    """An original upload and its host-generated, content-addressed manifest."""

    name: str
    stored: str
    size: int
    sha256: str

    def __post_init__(self) -> None:
        if not is_safe_filename(self.name):
            raise InvalidAttachmentError("Недопустимое имя файла.")
        if not is_safe_filename(self.stored):
            raise InvalidAttachmentError("Недопустимое имя сохранённого вложения.")
        if isinstance(self.size, bool) or not isinstance(self.size, int) or self.size < 0:
            raise InvalidAttachmentError("Недопустимый размер вложения.")
        if not isinstance(self.sha256, str) or re.fullmatch(r"[a-f0-9]{64}", self.sha256) is None:
            raise InvalidAttachmentError("Не удалось проверить содержимое вложения.")


@dataclass(frozen=True, slots=True)
class Brief:
    """The normalized text, selected mode, and ordered original attachments."""

    text: str
    mode: Mode = Mode.AUTO
    attachments: tuple[Attachment, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.text, str) or not self.text.strip():
            raise InvalidBriefError("Введите запрос.")
        if len(self.text) > MAX_BRIEF_LENGTH:
            raise InvalidBriefError("Текст запроса длиннее 32000 символов.")
        try:
            mode = Mode(self.mode)
        except (ValueError, TypeError) as error:
            raise InvalidBriefError("Выберите допустимый режим.") from error
        attachments = tuple(self.attachments)
        if any(not isinstance(attachment, Attachment) for attachment in attachments):
            raise InvalidAttachmentError("Недопустимое вложение.")
        if len(attachments) > MAX_ATTACHMENTS:
            raise InvalidAttachmentError("Можно приложить не больше восьми файлов.")
        if len({attachment.stored for attachment in attachments}) != len(attachments):
            raise InvalidAttachmentError("Имена сохранённых вложений должны быть уникальны.")
        if sum(attachment.size for attachment in attachments) > MAX_INPUT_BYTES:
            raise InputTooLargeError("Суммарный размер вложений больше 32 МиБ.")
        object.__setattr__(self, "text", self.text.strip())
        object.__setattr__(self, "mode", mode)
        object.__setattr__(self, "attachments", attachments)


@dataclass(frozen=True, slots=True)
class CreationResult:
    """A response and artifact names whose bytes the workspace has verified.

    File verification, including MP4/H.264 inspection, belongs to the adapter.
    Constructing this value never substitutes for inspecting the original bytes.
    """

    answer: str
    files: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.answer, str):
            raise DomainError("Pi вернул недопустимый ответ.")
        files = tuple(self.files)
        for name in files:
            suffix = "." + name.rpartition(".")[2].lower() if isinstance(name, str) else ""
            if (
                not is_safe_filename(name)
                or name.startswith(".")
                or "." not in name
                or suffix not in RESULT_SUFFIXES
            ):
                raise DomainError("Pi вернул недопустимое имя готового файла.")
        if len(set(files)) != len(files):
            raise DomainError("Pi вернул повторяющиеся имена готовых файлов.")
        if not self.answer.strip() and not files:
            raise DomainError("Pi не создал ни ответа, ни готовых файлов.")
        object.__setattr__(self, "files", files)

    @property
    def has_video(self) -> bool:
        """Whether the verified artifacts contain an MP4."""
        return any(name.lower().endswith(".mp4") for name in self.files)
