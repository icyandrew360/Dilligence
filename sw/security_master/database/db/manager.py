"""Unified database manager and FastAPI dependency providers."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sw.security_master.database.config import Settings, get_settings
from sw.security_master.database.db.clickhouse import ClickHouseClient
from sw.security_master.database.db.postgres import PostgresClient

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages PostgreSQL and ClickHouse client lifecycles."""

    def __init__(self, settings: Settings | None = None) -> None:
        self._settings = settings or get_settings()
        self.postgres = PostgresClient(self._settings)
        self.clickhouse = ClickHouseClient(self._settings)

    async def connect(self, *, fail_fast: bool | None = None) -> None:
        should_fail_fast = (
            self._settings.should_fail_fast_on_connect if fail_fast is None else fail_fast
        )
        try:
            await self.postgres.connect(wait=should_fail_fast)
        except Exception as exc:
            if should_fail_fast:
                raise
            logger.warning("Initial PostgreSQL connection setup failed: %s", exc)

        try:
            await self.clickhouse.connect()
        except Exception as exc:
            if should_fail_fast:
                raise
            logger.warning("Initial ClickHouse connection setup failed: %s", exc)

    async def close(self) -> None:
        await asyncio.gather(
            self.postgres.close(),
            self.clickhouse.close(),
            return_exceptions=True,
        )

    async def health(self) -> dict[str, Any]:
        pg_status, ch_status = await asyncio.gather(
            self.postgres.ping(),
            self.clickhouse.ping(),
        )
        all_ok = bool(pg_status["ok"] and ch_status["ok"])
        return {
            "status": "ok" if all_ok else "degraded",
            "services": {
                "postgres": pg_status,
                "clickhouse": ch_status,
            },
        }


_default_db: DatabaseManager | None = None


def get_db() -> DatabaseManager:
    """Return the lazily instantiated default DatabaseManager."""
    global _default_db
    if _default_db is None:
        _default_db = DatabaseManager()
    return _default_db


def get_postgres() -> PostgresClient:
    return get_db().postgres


def get_clickhouse() -> ClickHouseClient:
    return get_db().clickhouse


def __getattr__(name: str) -> Any:
    if name == "db":
        return get_db()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
