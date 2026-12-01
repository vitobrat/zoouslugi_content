"""Compose the workbench API and the historical request archive."""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware

from creation.application.outbound_services import Author
from creation.application.services import ContentRequestService
from creation.infrastructure.database import Database
from creation.infrastructure.runtime import StoreLock, run_store_operation
from creation.infrastructure.unit_of_work import SqlAlchemyUnitOfWork
from creation.interfaces.errors import register_error_handlers
from creation.interfaces.routes import router
from creation.interfaces.security import LocalUISecurityMiddleware
from workbench.application.ports import Executor, Objects
from workbench.application.services import Workbench
from workbench.infrastructure.repository import SQLite
from workbench.infrastructure.readiness import read_status
from workbench.interfaces.routes import register_handlers, router as workbench_router
from workbench.migrate import store_path, upgrade, wait_ready
from workbench.worker import Worker

ROOT = Path(__file__).resolve().parent


class StudioFiles(StaticFiles):
    """Resolve client-side navigation while preserving genuine API and asset 404s."""

    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404 or path.startswith(("api/", "assets/")) or Path(path).suffix:
                raise
            return await super().get_response("index.html", scope)


class LocalLegacyAuthor:
    """Load Pi only after an explicitly enabled legacy submission."""

    def __init__(self, workspace):
        self.workspace = workspace

    async def generate(self, request):
        from creation.infrastructure.author import PiAuthor

        return await PiAuthor(self.workspace).generate(request)


def create_app(
    store: Path | None = None,
    author: Author | None = None,
    objects: Objects | None = None,
    *,
    executor: Executor | None = None,
) -> FastAPI:
    """Build the local UI and API without opening a store before lifespan."""
    store = (Path(store) if store is not None else store_path()).resolve()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Own the store from migration through final task cancellation."""
        from creation.infrastructure.workspace import Workspace

        lock = StoreLock(store)
        database: Database | None = None
        service: ContentRequestService | None = None
        try:
            await run_store_operation(lock.acquire)
            migration_mode = os.getenv("PI_STUDIO_MIGRATIONS", "auto")
            if migration_mode == "auto":
                await run_store_operation(upgrade, store)
            elif migration_mode == "wait":
                await wait_ready(store)
            else:
                raise ValueError("PI_STUDIO_MIGRATIONS: ожидается auto или wait.")
            database = Database(store)
            sessions = database.sessions
            workspace = Workspace(store)
            service = ContentRequestService(
                lambda: SqlAlchemyUnitOfWork(sessions),
                workspace,
                author if author is not None else LocalLegacyAuthor(workspace),
            )
            app.state.creation = service
            if objects is None:
                from workbench.infrastructure.objects import from_env

                object_store = from_env()
            else:
                object_store = objects
            app.state.workbench = Workbench(SQLite(store), object_store)
            await service.recover_interrupted_requests()
            if executor is not None:
                async with Worker(store, executor).background():
                    yield
            else:
                yield
        finally:
            try:
                if service is not None:
                    await service.shutdown()
            finally:
                try:
                    if database is not None:
                        await database.close()
                finally:
                    await run_store_operation(lock.release)

    app = FastAPI(
        title="Pi Content Studio",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    hosts = ["127.0.0.1", "localhost"]
    if author is not None or objects is not None:
        hosts.append("testserver")
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=hosts)
    app.add_middleware(LocalUISecurityMiddleware)
    register_error_handlers(app)
    register_handlers(app)
    if os.getenv("PI_LEGACY_READONLY", "0") == "1":
        archive = APIRouter(routes=[route for route in router.routes if "GET" in route.methods])
        app.include_router(archive)
    else:
        app.include_router(router)
    app.include_router(workbench_router)

    @app.get("/api/v1/runtime")
    async def runtime_status():
        """Report credential readiness without mounting user secrets in the web service."""
        return await run_store_operation(read_status, store)

    @app.get("/healthz")
    async def health():
        """Report readiness after successful migration and startup."""
        return {"status": "ok"}

    app.mount("/", StudioFiles(directory=ROOT / "frontend/dist", html=True, check_dir=False), name="ui")
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=8000, proxy_headers=False)
