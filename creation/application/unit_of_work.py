"""Transaction ports used by creation use cases."""

from types import TracebackType
from typing import Protocol, Self

from creation.domain.repositories import ContentRequestRepository


class UnitOfWork(Protocol):
    """One repository session and an explicit commit boundary."""

    @property
    def requests(self) -> ContentRequestRepository:
        """Return the repository participating in this transaction."""
        ...

    async def __aenter__(self) -> Self:
        """Begin a repository session."""
        ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        """Roll back uncommitted changes and release the session."""
        ...

    async def commit(self) -> None:
        """Commit the aggregate before reporting success."""
        ...

    async def rollback(self) -> None:
        """Discard changes that have not been committed."""
        ...


class UnitOfWorkFactory(Protocol):
    """Provide an independent transaction for each use case."""

    def __call__(self) -> UnitOfWork:
        """Create a fresh unit of work."""
        ...
