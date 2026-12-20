"""Shared async fixtures for Security Master domain repository tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

import psycopg
import pytest_asyncio
from psycopg import AsyncConnection

from sw.security_master.database.config import Settings
from sw.security_master.database.db.postgres import PostgresClient
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork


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
async def postgres_client() -> AsyncIterator[PostgresClient]:
    """Pool-backed PostgresClient for multi-connection concurrency & UoW lifecycle tests."""
    client = PostgresClient(Settings())
    await client.connect()
    try:
        yield client
    finally:
        await client.close()
