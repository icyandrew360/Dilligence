"""FastAPI application entrypoint."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from sw import __version__
from sw.api.errors import register_exception_handlers
from sw.api.routes import api_v1_router
from sw.api.routes.health import router as health_router
from sw.security_master.database.db import db


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await db.connect()
    try:
        yield
    finally:
        await db.close()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Dilligence API",
        version=__version__,
        description="Point-in-time quantitative investment research & portfolio construction API",
        lifespan=lifespan,
    )
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(api_v1_router)

    @app.get("/", tags=["meta"])
    async def root() -> dict[str, str]:
        return {
            "service": "dilligence",
            "version": __version__,
            "api_v1": "/api/v1",
            "docs": "/docs",
            "health": "/health",
        }

    return app


app = create_app()
