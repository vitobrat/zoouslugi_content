"""Ports for trusted authoring and request-local filesystem operations."""

from contextlib import AbstractContextManager
from pathlib import Path
from typing import BinaryIO, Protocol
from uuid import UUID

from creation.domain.entities import ContentRequest
from creation.domain.value_objects import Attachment


class Author(Protocol):
    """A trusted author that verifies artifact bytes before returning names."""

    async def generate(self, request: ContentRequest) -> tuple[str, tuple[str, ...]]:
        """Generate one response without retrying an accepted attempt.

        Raises:
            AuthorError: If generation fails with a publicly reportable reason.
            ValueError: If the author reports a generation or verification failure.
        """
        ...


class WorkspacePort(Protocol):
    """Request-local files, with no arbitrary paths exposed to the UI."""

    def stage(
        self, files: list[tuple[str, BinaryIO]],
    ) -> AbstractContextManager[tuple[tuple[Attachment, ...], Path]]:
        """Stage original bytes and remove unconsumed staging files on exit.

        Raises:
            ValueError: If an original attachment name is unacceptable.
            OverflowError: If the combined byte count exceeds the allowance.
        """
        ...

    def prepare(self, key: UUID, stage: Path | None) -> None:
        """Create a new workspace and adopt the staged inputs atomically."""
        ...

    def discard(self, key: UUID) -> None:
        """Remove only a newly prepared, uncommitted workspace."""
        ...

    def artifact(self, key: UUID, name: str) -> Path:
        """Return a validated regular, nonlinked file beneath the workspace.

        Raises:
            FileNotFoundError: If the file is absent or its path is unsafe.
        """
        ...

    def caption(self, key: UUID, names: tuple[str, ...]) -> str | None:
        """Read an allowlisted, size-limited caption without following links."""
        ...
