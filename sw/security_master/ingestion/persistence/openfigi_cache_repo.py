"""Async repository for ingestion.openfigi_mapping_cache."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from sw.core.database.rows import pydantic_row
from sw.security_master.ingestion.persistence.records import OpenFigiCacheEntry


class OpenFigiCacheRepository:
    """Data access layer for per-request-item OpenFIGI mapping caches."""

    def __init__(self, conn: AsyncConnection[Any]) -> None:
        self._conn = conn

    async def get_openfigi_cache_entries(
        self,
        keys: Sequence[tuple[str, str, str]],
    ) -> dict[tuple[str, str, str], OpenFigiCacheEntry]:
        if not keys:
            return {}
        id_types = [k[0] for k in keys]
        id_values = [k[1] for k in keys]
        exch_filters = [k[2] for k in keys]
        query = """
            WITH req AS (
                SELECT *
                FROM UNNEST(
                    %(id_types)s::text[],
                    %(id_values)s::text[],
                    %(exchange_filters)s::text[]
                ) AS r(id_type, id_value, exchange_filter)
            )
            SELECT
                c.id_type,
                c.id_value,
                c.exchange_filter,
                c.response_json,
                c.response_sha256,
                c.raw_artifact_id,
                c.fetched_at
            FROM ingestion.openfigi_mapping_cache c
            JOIN req r
              ON c.id_type = r.id_type
             AND c.id_value = r.id_value
             AND c.exchange_filter = r.exchange_filter
        """
        async with self._conn.cursor(row_factory=pydantic_row(OpenFigiCacheEntry)) as cur:
            await cur.execute(
                query,
                {
                    "id_types": id_types,
                    "id_values": id_values,
                    "exchange_filters": exch_filters,
                },
            )
            rows = await cur.fetchall()
        return {(row.id_type, row.id_value, row.exchange_filter): row for row in rows}

    async def upsert_openfigi_cache_entries(
        self,
        entries: Sequence[tuple[str, str, str, dict[str, Any], str, UUID | None]],
    ) -> None:
        if not entries:
            return
        query = """
            INSERT INTO ingestion.openfigi_mapping_cache (
                id_type, id_value, exchange_filter,
                response_json, response_sha256, raw_artifact_id, fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, now())
            ON CONFLICT (id_type, id_value, exchange_filter) DO UPDATE
            SET response_json = EXCLUDED.response_json,
                response_sha256 = EXCLUDED.response_sha256,
                raw_artifact_id = EXCLUDED.raw_artifact_id,
                fetched_at = now()
        """
        async with self._conn.cursor() as cur:
            await cur.executemany(
                query,
                [
                    (id_type, id_value, exchange_filter, Jsonb(resp_json), resp_sha, artifact_id)
                    for id_type, id_value, exchange_filter, resp_json, resp_sha, artifact_id in entries
                ],
            )
