"""Typed persistence ports for content request aggregates."""

from abc import ABC, abstractmethod
from uuid import UUID

from creation.domain.entities import ContentRequest


class ContentRequestRepository(ABC):
    """Collection-like access to complete content request aggregates."""

    @abstractmethod
    async def find_by_id(self, key: UUID) -> ContentRequest | None:
        """Return a complete request, or None when its identity is unknown."""

    @abstractmethod
    async def find_recent(self, limit: int = 100) -> list[ContentRequest]:
        """Return recent requests in descending acceptance order."""

    @abstractmethod
    async def find_running(self) -> list[ContentRequest]:
        """Return interrupted attempts without regenerating anything."""

    @abstractmethod
    async def save(self, request: ContentRequest) -> ContentRequest:
        """Flush the complete aggregate without committing its transaction."""
