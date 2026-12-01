"""Dependency wiring and lifetime-safe multipart input translation."""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated, BinaryIO

from fastapi import Depends, HTTPException, Request
from pydantic import ValidationError
from starlette.datastructures import UploadFile

from creation.application.services import ContentRequestService
from creation.domain.value_objects import MAX_ATTACHMENTS
from creation.interfaces.schemas import SubmitRequest


async def get_request_service(request: Request) -> ContentRequestService:
    """Use the lifespan-owned service so all requests share one admission lock."""
    return request.app.state.creation


ContentRequestServiceDep = Annotated[ContentRequestService, Depends(get_request_service)]


@dataclass(frozen=True, slots=True)
class UploadedRequest:
    """Validated form fields and streams kept open for the entire use case."""

    body: SubmitRequest
    files: list[tuple[str, BinaryIO]]


async def get_uploaded_request(request: Request) -> AsyncIterator[UploadedRequest]:
    """Parse bounded multipart input and close uploads after admission finishes."""
    async with request.form(
        max_files=MAX_ATTACHMENTS, max_fields=3, max_part_size=128000,
    ) as form:
        try:
            body = SubmitRequest(
                id=form.get("id"), text=form.get("text"), mode=form.get("mode", "auto"),
            )
        except ValidationError as error:
            raise HTTPException(
                422, "Проверьте текст запроса и его идентификатор.",
            ) from error
        files = form.getlist("files")
        if not files or not all(isinstance(item, UploadFile) for item in files):
            raise HTTPException(422, "Выберите файлы для вложения.")
        yield UploadedRequest(
            body,
            [
                (item.filename or "", item.file)
                for item in files
                if isinstance(item, UploadFile)
            ],
        )


UploadedRequestDep = Annotated[UploadedRequest, Depends(get_uploaded_request)]
