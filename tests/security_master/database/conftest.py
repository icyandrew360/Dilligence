"""Shared fixtures and factory helpers for Security Master schema tests."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import date
from uuid import UUID

import psycopg
import pytest_asyncio
from psycopg import AsyncConnection

from sw.security_master.database.config import Settings


@pytest_asyncio.fixture
async def db_conn() -> AsyncIterator[AsyncConnection]:
    """Open an isolated transaction per test and roll back on teardown."""
    settings = Settings()
    conn = await psycopg.AsyncConnection.connect(settings.postgres_dsn, autocommit=False)
    try:
        yield conn
    finally:
        await conn.rollback()
        await conn.close()


async def create_issuer(conn: AsyncConnection, status: str = "active") -> UUID:
    async with conn.cursor() as cur:
        await cur.execute(
            "INSERT INTO reference.issuer (status) VALUES (%s) RETURNING issuer_id",
            (status,),
        )
        row = await cur.fetchone()
        assert row is not None
        return row[0]


async def create_instrument(
    conn: AsyncConnection,
    issuer_id: UUID,
    *,
    security_type: str = "common_stock",
    share_class: str | None = None,
    share_class_figi: str | None = None,
    is_primary: bool = False,
    status: str = "active",
) -> UUID:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            INSERT INTO reference.instrument (
                issuer_id, security_type, share_class, share_class_figi, is_primary, status
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING instrument_id
            """,
            (issuer_id, security_type, share_class, share_class_figi, is_primary, status),
        )
        row = await cur.fetchone()
        assert row is not None
        return row[0]


async def create_listing(
    conn: AsyncConnection,
    instrument_id: UUID,
    *,
    exchange: str = "XNAS",
    currency: str = "USD",
    is_primary: bool = False,
    status: str = "active",
    listed_date: date | None = date(2010, 1, 1),
    delisted_date: date | None = None,
    delisting_reason: str | None = None,
) -> UUID:
    async with conn.cursor() as cur:
        await cur.execute(
            """
            INSERT INTO reference.listing (
                instrument_id, exchange, currency, is_primary, status,
                listed_date, delisted_date, delisting_reason
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING listing_id
            """,
            (
                instrument_id,
                exchange,
                currency,
                is_primary,
                status,
                listed_date,
                delisted_date,
                delisting_reason,
            ),
        )
        row = await cur.fetchone()
        assert row is not None
        return row[0]
