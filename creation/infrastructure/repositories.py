"""Async SQLAlchemy mapping for content request aggregates."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from creation.domain.entities import ContentRequest
from creation.domain.exceptions import ConflictError
from creation.domain.repositories import ContentRequestRepository
from creation.domain.value_objects import Attachment, Brief, Mode, RequestStatus
from creation.infrastructure.models import ContentRequestModel


class SqlAlchemyContentRequestRepository(ContentRequestRepository):
    """Persist aggregate snapshots without exposing ORM models to the domain."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def find_by_id(self, key: UUID) -> ContentRequest | None:
        model = await self._session.get(ContentRequestModel, str(key))
        return self._to_entity(model) if model is not None else None

    async def find_recent(self, limit: int = 100) -> list[ContentRequest]:
        rows = await self._session.scalars(
            select(ContentRequestModel)
            .order_by(ContentRequestModel.started.desc(), ContentRequestModel.id.desc())
            .limit(limit),
        )
        return [self._to_entity(row) for row in rows]

    async def find_running(self) -> list[ContentRequest]:
        rows = await self._session.scalars(
            select(ContentRequestModel)
            .where(ContentRequestModel.status == RequestStatus.RUNNING.value)
            .order_by(ContentRequestModel.started),
        )
        return [self._to_entity(row) for row in rows]

    async def save(self, request: ContentRequest) -> ContentRequest:
        try:
            model = await self._session.merge(self._to_model(request))
            await self._session.flush()
        except IntegrityError as error:
            raise ConflictError(
                "Запрос уже принят или Pi ещё работает над предыдущим запросом.",
            ) from error
        return self._to_entity(model)

    @staticmethod
    def _to_model(request: ContentRequest) -> ContentRequestModel:
        return ContentRequestModel(
            id=str(request.id),
            text=request.brief.text,
            mode=request.brief.mode.value,
            attachments=[
                {
                    "name": item.name,
                    "stored": item.stored,
                    "size": item.size,
                    "sha256": item.sha256,
                }
                for item in request.brief.attachments
            ],
            started=request.started.timestamp(),
            finished=request.finished.timestamp() if request.finished is not None else None,
            status=request.status.value,
            answer=request.answer,
            files=list(request.files),
        )

    @staticmethod
    def _to_entity(model: ContentRequestModel) -> ContentRequest:
        return ContentRequest(
            id=UUID(model.id),
            brief=Brief(
                model.text,
                Mode(model.mode),
                tuple(
                    Attachment(
                        name=str(item["name"]),
                        stored=str(item["stored"]),
                        size=int(item["size"]),
                        sha256=str(item["sha256"]),
                    )
                    for item in model.attachments
                ),
            ),
            started=datetime.fromtimestamp(model.started, UTC),
            finished=datetime.fromtimestamp(model.finished, UTC) if model.finished is not None else None,
            status=RequestStatus(model.status),
            answer=model.answer,
            files=tuple(model.files),
        )
