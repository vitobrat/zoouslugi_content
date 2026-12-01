"""Explicit async SQLAlchemy transaction boundaries."""

from types import TracebackType
from typing import Self

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from creation.domain.repositories import ContentRequestRepository
from creation.infrastructure.repositories import SqlAlchemyContentRequestRepository


class SqlAlchemyUnitOfWork:
    """One short-lived database session; closing never implicitly commits."""

    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions
        self._session: AsyncSession | None = None
        self._requests: ContentRequestRepository | None = None

    @property
    def requests(self) -> ContentRequestRepository:
        """Return the repository bound to the entered transaction."""
        if self._requests is None:
            raise RuntimeError("The unit of work has not been entered.")
        return self._requests

    async def __aenter__(self) -> Self:
        self._session = self._sessions()
        self._requests = SqlAlchemyContentRequestRepository(self._session)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._session is not None:
            try:
                await self._session.rollback()
            finally:
                await self._session.close()
                self._session = None
                self._requests = None

    async def commit(self) -> None:
        """Commit explicitly while the caller can still report failure."""
        if self._session is None:
            raise RuntimeError("The unit of work has not been entered.")
        await self._session.commit()

    async def rollback(self) -> None:
        """Roll back failed admission before its workspace is discarded."""
        if self._session is not None:
            await self._session.rollback()
