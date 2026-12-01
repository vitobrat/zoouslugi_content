"""Versioned, thin request routes for the one-step creation UI."""

from uuid import UUID

from fastapi import APIRouter
from fastapi.responses import FileResponse

from creation.interfaces.dependencies import ContentRequestServiceDep, UploadedRequestDep
from creation.interfaces.schemas import (
    RequestDetailResponse,
    RequestResponse,
    RequestSummaryResponse,
    SubmitRequest,
)

router = APIRouter(prefix="/api/v1/requests", tags=["Requests"])


@router.get("")
async def list_requests(service: ContentRequestServiceDep) -> list[RequestSummaryResponse]:
    """List the latest one hundred accepted requests."""
    return [
        RequestSummaryResponse.from_entity(request)
        for request in await service.list_requests()
    ]


@router.post("", status_code=202)
async def submit_request(body: SubmitRequest, service: ContentRequestServiceDep) -> RequestResponse:
    """Accept one brief, or read its identical idempotent replay."""
    return RequestResponse.from_entity(
        await service.submit_request(body.id, body.text, body.mode),
    )


@router.post("/with-files", status_code=202)
async def submit_request_with_files(
    upload: UploadedRequestDep, service: ContentRequestServiceDep,
) -> RequestResponse:
    """Accept one brief with its original, content-checked attachments."""
    return RequestResponse.from_entity(
        await service.submit_with_files(
            upload.body.id, upload.body.text, upload.body.mode, upload.files,
        ),
    )


@router.get("/{key}", response_model_exclude_unset=True)
async def get_request(key: UUID, service: ContentRequestServiceDep) -> RequestDetailResponse:
    """Read one request and its optional ready caption."""
    request = await service.get_request(key)
    return RequestDetailResponse.from_entity(request, await service.get_caption(request))


@router.get("/{key}/files/{name}")
async def get_request_artifact(
    key: UUID, name: str, service: ContentRequestServiceDep,
) -> FileResponse:
    """Download only a persisted, verified result artifact."""
    path = await service.get_artifact(key, name)
    inline = path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".mp4"}
    return FileResponse(
        path, filename=name, content_disposition_type="inline" if inline else "attachment",
    )
