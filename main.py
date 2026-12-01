"""Composition root for the local, single-step Pi content studio."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from creation.application.outbound_services import Author
from creation.application.services import ContentRequestService
from creation.infrastructure.database import Database, migrate
from creation.infrastructure.runtime import StoreLock, run_store_operation
from creation.infrastructure.unit_of_work import SqlAlchemyUnitOfWork
from creation.interfaces.errors import register_error_handlers
from creation.interfaces.routes import router
from creation.interfaces.security import LocalUISecurityMiddleware

ROOT = Path(__file__).resolve().parent


def create_app(store: Path | None = None, author: Author | None = None) -> FastAPI:
    """Build the local UI and API without opening a store before lifespan."""
    store = (store if store is not None else ROOT / "data").resolve()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        """Own the store from migration through final task cancellation."""
        from creation.infrastructure.author import PiAuthor
        from creation.infrastructure.workspace import Workspace

        lock = StoreLock(store)
        database: Database | None = None
        service: ContentRequestService | None = None
        try:
            await run_store_operation(lock.acquire)
            await run_store_operation(migrate, store)
            database = Database(store)
            sessions = database.sessions
            workspace = Workspace(store)
            service = ContentRequestService(
                lambda: SqlAlchemyUnitOfWork(sessions),
                workspace,
                author if author is not None else PiAuthor(workspace),
            )
            app.state.creation = service
            await service.recover_interrupted_requests()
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
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.add_middleware(LocalUISecurityMiddleware)
    register_error_handlers(app)
    app.include_router(router)
    app.mount("/", StaticFiles(directory=ROOT / "frontend/dist", html=True, check_dir=False), name="ui")
    return app


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(), host="127.0.0.1", port=8194, proxy_headers=False)
