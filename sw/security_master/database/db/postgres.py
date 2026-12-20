"""Async PostgreSQL connection pool client."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from psycopg import AsyncConnection
from psycopg_pool import AsyncConnectionPool

from sw.security_master.database.config import Settings

logger = logging.getLogger(__name__)


class PostgresClient:
    """Thin wrapper around psycopg's AsyncConnectionPool."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pool: AsyncConnectionPool | None = None

    @property
    def statement_timeout_ms(self) -> int:
        return self._settings.postgres_statement_timeout_ms

    async def connect(self, *, wait: bool | None = None) -> None:
        if self._pool is not None:
            return
        should_wait = self._settings.should_fail_fast_on_connect if wait is None else wait
        pool = AsyncConnectionPool(
            conninfo=self._settings.postgres_dsn,
            min_size=self._settings.postgres_pool_min_size,
            max_size=self._settings.postgres_pool_max_size,
            open=False,
            kwargs={"connect_timeout": 5},
        )
        try:
            await pool.open(wait=should_wait)
        except BaseException:
            await pool.close()
            raise
        self._pool = pool

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @asynccontextmanager
    async def connection(self, timeout: float = 5.0) -> AsyncIterator[AsyncConnection[Any]]:
        if self._pool is None:
            await self.connect()
        assert self._pool is not None
        async with self._pool.connection(timeout=timeout) as conn:
            yield conn

    async def ping(self) -> dict[str, Any]:
        start = time.perf_counter()
        try:
            async with self.connection(timeout=3.0) as conn, conn.cursor() as cur:
                await cur.execute("SELECT 1")
                row = await cur.fetchone()
                ok = row is not None and row[0] == 1
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return {"ok": ok, "latency_ms": latency_ms}
        except Exception as exc:
            logger.warning("PostgreSQL health check failed: %s", exc)
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return {"ok": False, "latency_ms": latency_ms, "error": str(exc)}
