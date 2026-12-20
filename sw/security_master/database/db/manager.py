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

    async def connect(self) -> None:
        try:
            await self.postgres.connect()
        except Exception as exc:
            logger.warning("Initial PostgreSQL connection setup failed: %s", exc)

        try:
            await self.clickhouse.connect()
        except Exception as exc:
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


db = DatabaseManager()


def get_db() -> DatabaseManager:
    return db


def get_postgres() -> PostgresClient:
    return db.postgres


def get_clickhouse() -> ClickHouseClient:
    return db.clickhouse
