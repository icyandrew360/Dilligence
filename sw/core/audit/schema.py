"""Idempotent ingestion/audit metadata DDL path and bootstrap helper."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from psycopg import AsyncConnection

from sw.core.config import PROJECT_ROOT

INGESTION_DDL_PATH: Path = (
    PROJECT_ROOT / "infra" / "postgres" / "init" / "003_ingestion_metadata.sql"
)


async def ensure_ingestion_schema(conn: AsyncConnection[Any]) -> None:
    """Apply idempotent 003_ingestion_metadata.sql DDL."""
    ddl = INGESTION_DDL_PATH.read_text(encoding="utf-8")
    async with conn.cursor() as cur:
        await cur.execute(ddl)
