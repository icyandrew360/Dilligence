"""Shared async fixtures for FastAPI Security Master end-to-end tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import psycopg
import pytest_asyncio
from fastapi import FastAPI
from psycopg import AsyncConnection

from sw.api.dependencies import (
    get_lineage_service,
    get_resolution_service,
    get_universe_service,
    get_uow,
)
from sw.api.main import create_app
from sw.security_master.database.config import Settings
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services import LineageService, ResolutionService, UniverseService


@pytest_asyncio.fixture
async def db_conn() -> AsyncIterator[AsyncConnection]:
    """Open an isolated forced-rollback transaction per test so nested UoWs use SAVEPOINTs."""
    settings = Settings()
    conn = await psycopg.AsyncConnection.connect(settings.postgres_dsn, autocommit=False)
    try:
        async with conn.transaction(force_rollback=True):
            yield conn
    finally:
        await conn.close()


@pytest_asyncio.fixture
async def uow(db_conn: AsyncConnection) -> AsyncIterator[SecurityMasterUnitOfWork]:
    """Direct UoW bound to the test transaction for arranging seed data when desired."""
    async with SecurityMasterUnitOfWork.from_connection(db_conn) as unit:
        yield unit


@pytest_asyncio.fixture
async def api_app(db_conn: AsyncConnection) -> AsyncIterator[FastAPI]:
    """Create a FastAPI app wired to the rolled-back test connection via dependency overrides."""
    app = create_app()

    async def _override_uow() -> AsyncIterator[SecurityMasterUnitOfWork]:
        async with SecurityMasterUnitOfWork.from_connection(db_conn) as unit:
            yield unit

    app.dependency_overrides[get_uow] = _override_uow
    app.dependency_overrides[get_resolution_service] = (
        lambda: ResolutionService.from_connection(db_conn)
    )
    app.dependency_overrides[get_lineage_service] = (
        lambda: LineageService.from_connection(db_conn)
    )
    app.dependency_overrides[get_universe_service] = (
        lambda: UniverseService.from_connection(db_conn)
    )
    try:
        yield app
    finally:
        app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def client(api_app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """Async httpx client bound directly to the FastAPI ASGI app."""
    transport = httpx.ASGITransport(app=api_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client
