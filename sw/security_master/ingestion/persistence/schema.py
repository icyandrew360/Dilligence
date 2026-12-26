"""Idempotent Security Master ingestion & corporate actions schema bootstrap helpers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from psycopg import AsyncConnection

from sw.core.config import PROJECT_ROOT
from sw.core.ingestion.persistence.schema import ensure_ingestion_schema

CORPORATE_ACTIONS_DDL_PATH: Path = (
    PROJECT_ROOT / "infra" / "postgres" / "init" / "004_corporate_actions.sql"
)


async def ensure_security_master_ingestion_schema(conn: AsyncConnection[Any]) -> None:
    """Apply idempotent 003_ingestion_metadata.sql and 004_corporate_actions.sql DDL."""
    await ensure_ingestion_schema(conn)
    ddl = CORPORATE_ACTIONS_DDL_PATH.read_text(encoding="utf-8")
    async with conn.cursor() as cur:
        await cur.execute(ddl)


async def ensure_corporate_actions_schema(conn: AsyncConnection[Any]) -> None:
    """Apply idempotent 003 + 004 DDL required for corporate actions maintenance."""
    await ensure_security_master_ingestion_schema(conn)
