"""Idempotent ingestion & corporate actions schema DDL paths and bootstrap helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from psycopg import AsyncConnection

from sw.security_master.database.config import PROJECT_ROOT

INGESTION_DDL_PATH: Path = (
    PROJECT_ROOT / "infra" / "postgres" / "init" / "003_ingestion_metadata.sql"
)
CORPORATE_ACTIONS_DDL_PATH: Path = (
    PROJECT_ROOT / "infra" / "postgres" / "init" / "004_corporate_actions.sql"
)


async def ensure_ingestion_schema(conn: AsyncConnection[Any]) -> None:
    """Apply idempotent 003_ingestion_metadata.sql and 004_corporate_actions.sql DDL."""
    for ddl_path in (INGESTION_DDL_PATH, CORPORATE_ACTIONS_DDL_PATH):
        ddl = ddl_path.read_text(encoding="utf-8")
        async with conn.cursor() as cur:
            await cur.execute(ddl)


async def ensure_corporate_actions_schema(conn: AsyncConnection[Any]) -> None:
    """Apply idempotent 003 + 004 DDL required for corporate actions maintenance."""
    await ensure_ingestion_schema(conn)
