"""One HTTP translation point for domain failures."""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from creation.domain.exceptions import (
    ConflictError,
    DomainError,
    InputTooLargeError,
    InvalidAttachmentError,
    InvalidBriefError,
    NotFoundError,
)


async def domain_error_handler(request: Request, error: DomainError) -> JSONResponse:
    """Translate a domain error without changing the public detail envelope."""
    status_code = 400
    if isinstance(error, ConflictError):
        status_code = 409
    elif isinstance(error, NotFoundError):
        status_code = 404
    elif isinstance(error, InputTooLargeError):
        status_code = 413
    elif isinstance(error, (InvalidBriefError, InvalidAttachmentError)):
        status_code = 422
    return JSONResponse({"detail": str(error)}, status_code=status_code)


def register_error_handlers(app: FastAPI) -> None:
    """Install creation's exception mapping on the composition root."""
    app.add_exception_handler(DomainError, domain_error_handler)
