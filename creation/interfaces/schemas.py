"""Pydantic HTTP contracts preserving the original single-request UI shape."""

from uuid import UUID

from pydantic import BaseModel, Field

from creation.domain.entities import ContentRequest
from creation.domain.value_objects import MAX_BRIEF_LENGTH, Attachment, Mode, RequestStatus


class SubmitRequest(BaseModel):
    """The client identity, original text, and optional output mode."""

    id: UUID
    text: str = Field(min_length=1, max_length=MAX_BRIEF_LENGTH)
    mode: Mode = Mode.AUTO


class AttachmentResponse(BaseModel):
    """The original attachment manifest, without host filesystem paths."""

    name: str
    stored: str
    size: int
    sha256: str

    @classmethod
    def from_value(cls, attachment: Attachment) -> "AttachmentResponse":
        """Map one immutable attachment to its public manifest."""
        return cls(
            name=attachment.name,
            stored=attachment.stored,
            size=attachment.size,
            sha256=attachment.sha256,
        )


class RequestResponse(BaseModel):
    """A full accepted request using the 8193 JSON field names and timestamps."""

    id: UUID
    text: str
    started: float
    finished: float | None
    status: RequestStatus
    answer: str
    files: list[str]
    attachments: list[AttachmentResponse]
    mode: Mode

    @classmethod
    def from_entity(cls, request: ContentRequest) -> "RequestResponse":
        """Translate the aggregate explicitly without ORM or attribute magic."""
        return cls(
            id=request.id,
            text=request.brief.text,
            started=request.started.timestamp(),
            finished=request.finished.timestamp() if request.finished is not None else None,
            status=request.status,
            answer=request.answer,
            files=list(request.files),
            attachments=[
                AttachmentResponse.from_value(item) for item in request.brief.attachments
            ],
            mode=request.brief.mode,
        )


class RequestDetailResponse(RequestResponse):
    """A full request, optionally enriched with its verified caption."""

    caption: str | None = None

    @classmethod
    def from_entity(
        cls, request: ContentRequest, caption: str | None = None,
    ) -> "RequestDetailResponse":
        """Omit the caption field when no readable caption belongs to the result."""
        fields = RequestResponse.from_entity(request).model_dump()
        if caption is not None:
            fields["caption"] = caption
        return cls(**fields)


class RequestSummaryResponse(BaseModel):
    """The short, newest-first entry displayed by the request history."""

    id: UUID
    text: str
    status: RequestStatus
    started: float

    @classmethod
    def from_entity(cls, request: ContentRequest) -> "RequestSummaryResponse":
        """Keep the original one-hundred-character history preview."""
        return cls(
            id=request.id,
            text=request.brief.text[:100],
            status=request.status,
            started=request.started.timestamp(),
        )


class ErrorResponse(BaseModel):
    """A public error compatible with FastAPI's standard envelope."""

    detail: str
