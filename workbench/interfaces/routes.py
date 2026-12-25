"""Generation and creative HTTP endpoints, including version-scoped downloads."""

import hashlib
import json
import shutil
import tempfile
from contextlib import asynccontextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from workbench.application.io import offload
from workbench.application.services import StorageUnavailable, Workbench
from workbench.domain.model import CODEX_MODELS, DEFAULT_CODEX, Conflict, Invalid, Missing, filename
from workbench.interfaces.schemas import Brief, Command, Commission, Edit, Metadata, Revision, Turn

router = APIRouter(prefix="/api/v1", tags=["Workbench"])


def register_handlers(app: FastAPI) -> None:
    """Keep machine, domain and boundary errors in the same detail envelope."""
    @app.exception_handler(Invalid)
    async def invalid(_: Request, error: Invalid):
        status = 409 if isinstance(error, Conflict) else 404 if isinstance(error, Missing) else 422
        return JSONResponse({"detail": str(error)}, status_code=status)

    @app.exception_handler(RequestValidationError)
    async def malformed(_: Request, error: RequestValidationError):
        return JSONResponse({"detail": "Проверьте поля и идентификаторы запроса."}, status_code=422)

    @app.exception_handler(StorageUnavailable)
    async def unavailable(_: Request, error: StorageUnavailable):
        return JSONResponse({"detail": str(error)}, status_code=503)


def service(request: Request) -> Workbench:
    """Resolve the lifespan-owned application service."""
    return request.app.state.workbench


Service = Annotated[Workbench, Depends(service)]
Token = Annotated[UUID | None, Header(alias="Idempotency-Key")]


class _BriefParser(MultiPartParser):
    """Track the MIME closing boundary independently of HTTP end-of-stream."""

    complete = False

    def on_end(self) -> None:
        self.complete = True


@asynccontextmanager
async def _brief_form(request: Request):
    """Reject partial forms before accepting any files or reserving the command ID."""
    async def stream():
        async for chunk in request.stream():
            yield chunk
        # Fail inside parse() so Starlette closes even unfinished upload files.
        if not parser.complete:
            raise MultiPartException("Форма с вложениями передана не полностью.")

    parser = _BriefParser(request.headers, stream(), max_files=8, max_fields=7, max_part_size=128000)
    try:
        form = await parser.parse()
    except MultiPartException as error:
        raise HTTPException(400, error.message) from error
    try:
        yield form
    finally:
        await form.close()


def collect(folder: Path, key: UUID, uploads: list[UploadFile]) -> list:
    """Stage exact input bytes with bounded, host-generated paths."""
    result, total = [], 0
    for index, upload in enumerate(uploads):
        name = filename((upload.filename or "").replace("\\", "/").rsplit("/", 1)[-1])
        target = folder / str(index)
        digest, size = hashlib.sha256(), 0
        with target.open("xb") as stream:
            while chunk := upload.file.read(1024 * 1024):
                size += len(chunk)
                total += len(chunk)
                if total > 32 << 20:
                    raise HTTPException(413, "Суммарный размер вложений больше 32 МиБ.")
                stream.write(chunk)
                digest.update(chunk)
        sha = digest.hexdigest()
        result.append((target, {"name": name, "key": f"inputs/{key}/{index}/{sha}", "size": size, "sha256": sha}))
    return result


@router.get("/codex-models")
async def codex_models():
    """Expose the supported Pi catalog without reading account credentials."""
    return {"default": asdict(DEFAULT_CODEX), "models": CODEX_MODELS}


@router.post("/generations", status_code=202)
async def new_generation(request: Request, app: Service):
    """Accept JSON or a bounded multipart brief at the same endpoint."""
    mime = request.headers.get("content-type", "").split(";", 1)[0].lower()
    try:
        if mime == "application/json":
            body = Brief.model_validate(await request.json())
            await app.create(str(body.id), body.mode, body.text, [], body.idea_count, body.plan_styles, body.selection())
        elif mime == "multipart/form-data":
            async with _brief_form(request) as form:
                fields = {k: v for k, v in form.items() if k != "files"}
                if "idea_count" in fields:
                    value = fields["idea_count"]
                    if not isinstance(value, str) or len(value) > 2 or not value.isascii() or not value.isdecimal():
                        raise HTTPException(422, "Количество идей должно быть целым числом от 1 до 10.")
                    fields["idea_count"] = int(value)
                body = Brief.model_validate(fields)
                uploads = form.getlist("files")
                if any(not isinstance(item, UploadFile) for item in uploads):
                    raise HTTPException(422, "Проверьте имена полей и вложения.")
                with tempfile.TemporaryDirectory() as temporary:
                    inputs = await offload(collect, Path(temporary), body.id, uploads)
                    await app.create(str(body.id), body.mode, body.text, inputs, body.idea_count, body.plan_styles,
                                     body.selection())
        else:
            raise HTTPException(415, "Нужен JSON или форма с вложениями.")
    except (ValidationError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise HTTPException(422, "Проверьте бриф, формат и идентификатор генерации.") from error
    return {"id": body.id}


@router.get("/generations")
async def generations(app: Service):
    """List independent briefs, newest first."""
    return await app.view("generations")


@router.get("/generations/{key}")
async def generation(key: UUID, app: Service):
    """Show the visible lineup and original filenames."""
    return await app.view("generation", str(key))


@router.get("/ideas/{key}")
async def idea(key: UUID, app: Service):
    """Show the current revision and this idea's commissioned batches."""
    return await app.view("idea", str(key))


@router.patch("/ideas/{key}")
async def edit_idea(key: UUID, body: Edit, app: Service, token: Token = None):
    """Save a manual revision under the original identity."""
    await app.edit_idea(str(key), body.model_dump(exclude={"expected_revision"}), str(token) if token else None,
                        expected_revision=body.expected_revision)
    return {"id": key}


@router.delete("/ideas/{key}")
async def delete_idea(key: UUID, app: Service, token: Token = None):
    """Hide the idea and its descendants."""
    await app.hide("idea", str(key), str(token) if token else None)
    return {"id": key}


@router.post("/ideas/{key}/revisions", status_code=202)
async def revise(key: UUID, body: Revision, app: Service):
    """Ask the author to revise the current storyboard."""
    await app.revise(str(body.id), str(key), body.note, expected_revision=body.expected_revision)
    return {"id": body.id}


@router.post("/ideas/{key}/batches", status_code=202)
async def batch(key: UUID, body: Commission, app: Service):
    """Freeze a revision and admit the selected number of creative attempts."""
    await app.batch(str(body.id), str(key), body.note, body.expected_revision, body.creative_count)
    return {"id": body.id}


@router.post("/ideas/{key}/retry", status_code=202)
async def retry_idea(key: UUID, body: Command, app: Service):
    """Retry only this failed idea."""
    await app.retry(str(body.id), "idea", str(key))
    return {"id": body.id}


@router.get("/creatives/{key}")
async def creative(key: UUID, app: Service):
    """Show the selected result, historical versions and chat."""
    return await app.view("creative", str(key))


@router.patch("/creatives/{key}")
async def metadata(key: UUID, body: Metadata, app: Service, token: Token = None):
    """Update favorite or display title."""
    await app.metadata(str(key), body.title, body.favorite, str(token) if token else None)
    return {"id": key}


@router.delete("/creatives/{key}")
async def delete_creative(key: UUID, app: Service, token: Token = None):
    """Hide this creative only."""
    await app.hide("creative", str(key), str(token) if token else None)
    return {"id": key}


@router.post("/creatives/{key}/messages", status_code=202)
async def message(key: UUID, body: Turn, app: Service):
    """Persist the turn before responding, even if it cannot yet run."""
    await app.message(str(body.id), str(key), body.text,
                      expected_version_id=str(body.expected_version_id) if body.expected_version_id else None)
    return {"id": body.id}


@router.post("/creatives/{key}/restore")
async def restore(key: UUID, body: Command, app: Service):
    """Select the original without invoking the author."""
    await app.restore(str(body.id), str(key))
    return {"id": body.id}


@router.post("/creatives/{key}/retry", status_code=202)
async def retry_creative(key: UUID, body: Command, app: Service):
    """Retry this failed material or chat turn only."""
    await app.retry(str(body.id), "creative", str(key))
    return {"id": body.id}


class Download(FileResponse):
    """Release staged verified bytes even if the client disconnects."""

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            shutil.rmtree(Path(self.path).parent, ignore_errors=True)


@router.get("/versions/{key}/files/{name}")
async def download(key: UUID, name: str, app: Service):
    """Serve verified bytes with native MP4 range and attachment support."""
    folder = Path(tempfile.mkdtemp())
    try:
        path = folder / "download"
        digest = await app.fetch(str(key), name, path)
        inline = Path(name).suffix.lower() in {".mp4", ".png"}
        return Download(path, filename=name, content_disposition_type="inline" if inline else "attachment",
                        headers={"ETag": f"\"{digest}\""})
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
