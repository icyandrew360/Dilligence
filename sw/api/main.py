"""FastAPI application entrypoint."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from sw import __version__
from sw.api.errors import register_exception_handlers
from sw.api.middleware import RequestContextMiddleware
from sw.api.routes import api_v1_router
from sw.api.routes.health import router as health_router
from sw.api.routes.security_master import SECURITY_MASTER_ERROR_REGISTRATION
from sw.core.database import DatabaseManager, get_db, get_postgres


def create_app(database: DatabaseManager | None = None) -> FastAPI:
    """Create and configure a FastAPI application instance."""

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        target_db = database if database is not None else get_db()
        app_instance.state.db = target_db
        await target_db.connect()
        try:
            yield
        finally:
            await target_db.close()

    application = FastAPI(
        title="Dilligence API",
        version=__version__,
        description="Point-in-time quantitative investment research & portfolio construction API",
        lifespan=lifespan,
    )
    if database is not None:
        application.state.db = database
        application.dependency_overrides[get_db] = lambda: database
        application.dependency_overrides[get_postgres] = lambda: database.postgres

    application.add_middleware(RequestContextMiddleware)
    register_exception_handlers(
        application,
        domain_mappers=(SECURITY_MASTER_ERROR_REGISTRATION,),
    )
    application.include_router(health_router)
    application.include_router(api_v1_router)

    @application.get("/", tags=["meta"])
    async def root() -> dict[str, str]:
        return {
            "service": "dilligence",
            "version": __version__,
            "api_v1": "/api/v1",
            "docs": "/docs",
            "health": "/health",
        }

    return application


app = create_app()
