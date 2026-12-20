"""Shared async fixtures and collision-free identifier helpers for FastAPI API tests."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from uuid import uuid4

import httpx
import psycopg
import pytest
import pytest_asyncio
from fastapi import FastAPI
from psycopg import AsyncConnection

from sw.api.dependencies import (
    get_lineage_service,
    get_read_uow,
    get_resolution_service,
    get_universe_service,
    get_uow,
)
from sw.api.main import create_app
from sw.security_master.database.config import Settings
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services import LineageService, ResolutionService, UniverseService


def get_test_postgres_dsn() -> str:
    """Resolve the test database DSN, supporting TEST_POSTGRES_DSN or TEST_POSTGRES_DB."""
    override_dsn = os.getenv("TEST_POSTGRES_DSN")
    if override_dsn:
        return override_dsn
    settings = Settings()
    override_db = os.getenv("TEST_POSTGRES_DB")
    if override_db:
        settings = settings.model_copy(update={"postgres_db": override_db})
    return settings.postgres_dsn


class UniqueFactory:
    """Generate per-test synthetic identifiers that cannot collide with real seed/EDGAR data."""

    def __init__(self) -> None:
        self._prefix = uuid4().hex[:6].upper()
        self._seq = 0

    def _next_tag(self) -> str:
        self._seq += 1
        return f"{self._prefix}{self._seq:02d}"

    def ticker(self, label: str = "T") -> str:
        return f"{label.upper()}{self._next_tag()}"

    def exchange(self, label: str = "X") -> str:
        return f"{label.upper()}{self._next_tag()}"

    def cik(self) -> str:
        # 10-digit synthetic CIK starting with 99 to stay outside real SEC ranges
        num = (int(self._prefix, 16) + self._next_seq()) % 90_000_000
        return f"99{num:08d}"

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def isin(self, country: str = "XX") -> str:
        return f"{country.upper()}{self._next_tag()}01"

    def cusip(self) -> str:
        return f"Z{self._next_tag()}"

    def figi(self, suffix: str = "0") -> str:
        return f"BBG{self._next_tag()}{suffix.upper()}"

    def sedol(self) -> str:
        return f"S{self._next_tag()}"

    def ric(self, suffix: str = "T") -> str:
        return f"R{self._next_tag()}.{suffix.upper()}"

    def accession(self, year: str = "24") -> str:
        return f"{self.cik()}-{year}-{self._next_seq():06d}"


@pytest.fixture
def uid() -> UniqueFactory:
    """Return a per-test generator of collision-free synthetic identifiers."""
    return UniqueFactory()


@pytest_asyncio.fixture
async def db_conn() -> AsyncIterator[AsyncConnection]:
    """Open an isolated forced-rollback transaction per test so nested UoWs use SAVEPOINTs."""
    conn = await psycopg.AsyncConnection.connect(get_test_postgres_dsn(), autocommit=False)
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

    async def _override_read_uow() -> AsyncIterator[SecurityMasterUnitOfWork]:
        async with SecurityMasterUnitOfWork.from_connection(
            db_conn,
            read_only=True,
            repeatable_read=True,
        ) as unit:
            yield unit

    app.dependency_overrides[get_uow] = _override_uow
    app.dependency_overrides[get_read_uow] = _override_read_uow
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
