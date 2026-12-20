"""Tests for PostgreSQL extensions and Security Master table initialization."""

from __future__ import annotations

from psycopg import AsyncConnection

EXPECTED_TABLES = {
    "issuer",
    "issuer_history",
    "instrument",
    "instrument_lineage",
    "listing",
    "listing_ticker",
    "security_identifier",
    "listing_identifier",
    "filing",
}


async def test_extensions_and_tables_initialized(db_conn: AsyncConnection) -> None:
    async with db_conn.cursor() as cur:
        await cur.execute(
            "SELECT extname FROM pg_extension WHERE extname IN ('pgcrypto', 'btree_gist')"
        )
        extensions = {row[0] for row in await cur.fetchall()}
        assert extensions == {"pgcrypto", "btree_gist"}

        await cur.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'reference' AND table_type = 'BASE TABLE'
            """
        )
        tables = {row[0] for row in await cur.fetchall()}
        assert EXPECTED_TABLES.issubset(tables)
