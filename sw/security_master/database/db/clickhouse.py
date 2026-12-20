"""Async ClickHouse HTTP client with PyArrow and Polars support."""

from __future__ import annotations

import logging
import time
from typing import Any

import clickhouse_connect
import polars as pl
import pyarrow as pa
from clickhouse_connect.driver.asyncclient import AsyncClient

from sw.security_master.database.config import Settings

logger = logging.getLogger(__name__)


class ClickHouseClient:
    """Thin wrapper around clickhouse-connect's AsyncClient."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._client: AsyncClient | None = None

    async def connect(self) -> None:
        if self._client is not None:
            return
        self._client = await clickhouse_connect.get_async_client(
            host=self._settings.clickhouse_host,
            port=self._settings.clickhouse_port,
            username=self._settings.clickhouse_user,
            password=self._settings.clickhouse_password,
            database=self._settings.clickhouse_db,
            connect_timeout=5,
            send_receive_timeout=30,
        )

    async def ensure_connected(self) -> AsyncClient:
        if self._client is None:
            await self.connect()
        assert self._client is not None
        return self._client

    async def close(self) -> None:
        if self._client is not None:
            await self._client.close()
            self._client = None

    async def command(
        self,
        cmd: str,
        parameters: dict[str, Any] | None = None,
    ) -> Any:
        client = await self.ensure_connected()
        return await client.command(cmd, parameters=parameters)

    async def query_arrow(
        self,
        query: str,
        parameters: dict[str, Any] | None = None,
    ) -> pa.Table:
        client = await self.ensure_connected()
        return await client.query_arrow(query, parameters=parameters)

    async def query_polars(
        self,
        query: str,
        parameters: dict[str, Any] | None = None,
    ) -> pl.DataFrame:
        table = await self.query_arrow(query, parameters=parameters)
        df = pl.from_arrow(table)
        if isinstance(df, pl.Series):
            return df.to_frame()
        return df

    async def ping(self) -> dict[str, Any]:
        start = time.perf_counter()
        try:
            result = await self.command("SELECT 1")
            ok = int(result) == 1
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return {"ok": ok, "latency_ms": latency_ms}
        except Exception as exc:
            logger.warning("ClickHouse health check failed: %s", exc)
            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            return {"ok": False, "latency_ms": latency_ms, "error": str(exc)}
