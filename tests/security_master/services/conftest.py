"""Shared async fixtures for Security Master service integration tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

import psycopg
import pytest_asyncio
from psycopg import AsyncConnection

from sw.security_master.database.config import Settings
from sw.security_master.database.db.postgres import PostgresClient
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
    """Yield an active Unit of Work inside the rolled-back test connection."""
    async with SecurityMasterUnitOfWork.from_connection(db_conn) as unit:
        yield unit


@pytest_asyncio.fixture
def resolution_svc(uow: SecurityMasterUnitOfWork) -> ResolutionService:
    return ResolutionService.from_uow(uow)


@pytest_asyncio.fixture
def lineage_svc(uow: SecurityMasterUnitOfWork) -> LineageService:
    return LineageService.from_uow(uow)


@pytest_asyncio.fixture
def universe_svc(uow: SecurityMasterUnitOfWork) -> UniverseService:
    return UniverseService.from_uow(uow)


@pytest_asyncio.fixture
async def postgres_client() -> AsyncIterator[PostgresClient]:
    """Pool-backed PostgresClient for READ ONLY transaction and pool lifecycle verification."""
    client = PostgresClient(Settings())
    await client.connect()
    try:
        yield client
    finally:
        await client.close()
