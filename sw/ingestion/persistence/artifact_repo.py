"""Async repository for ingestion.raw_artifact and ingestion.openfigi_mapping_cache."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from sw.ingestion.persistence.records import OpenFigiCacheEntry, RawArtifactRecord
from sw.security_master.domain.repositories.base import pydantic_row

_ARTIFACT_COLUMNS = (
    "artifact_id, run_id, source, artifact_type, entity_key, content_sha256, "
    "storage_uri, http_etag, http_last_modified, byte_size, fetched_at"
)


class RawArtifactRepository:
    """Data access layer for immutable raw payload manifests and OpenFIGI item caches."""

    def __init__(self, conn: AsyncConnection[Any]) -> None:
        self._conn = conn

    async def record_raw_artifact(
        self,
        *,
        run_id: UUID,
        source: str,
        artifact_type: str,
        entity_key: str,
        content_sha256: str,
        storage_uri: str,
        byte_size: int,
        http_etag: str | None = None,
        http_last_modified: str | None = None,
    ) -> RawArtifactRecord:
        """Append-only insert of a raw artifact manifest; returns existing row on SHA match."""
        query = f"""
            WITH inserted AS (
                INSERT INTO ingestion.raw_artifact (
                    run_id, source, artifact_type, entity_key, content_sha256,
                    storage_uri, http_etag, http_last_modified, byte_size
                )
                VALUES (
                    %(run_id)s, %(source)s, %(artifact_type)s, %(entity_key)s, %(content_sha256)s,
                    %(storage_uri)s, %(http_etag)s, %(http_last_modified)s, %(byte_size)s
                )
                ON CONFLICT (source, artifact_type, entity_key, content_sha256) DO NOTHING
                RETURNING {_ARTIFACT_COLUMNS}
            )
            SELECT {_ARTIFACT_COLUMNS} FROM inserted
            UNION ALL
            SELECT {_ARTIFACT_COLUMNS}
            FROM ingestion.raw_artifact
            WHERE source = %(source)s
              AND artifact_type = %(artifact_type)s
              AND entity_key = %(entity_key)s
              AND content_sha256 = %(content_sha256)s
              AND NOT EXISTS (SELECT 1 FROM inserted)
        """
        async with self._conn.cursor(row_factory=pydantic_row(RawArtifactRecord)) as cur:
            await cur.execute(
                query,
                {
                    "run_id": run_id,
                    "source": source,
                    "artifact_type": artifact_type,
                    "entity_key": entity_key,
                    "content_sha256": content_sha256,
                    "storage_uri": storage_uri,
                    "http_etag": http_etag,
                    "http_last_modified": http_last_modified,
                    "byte_size": byte_size,
                },
            )
            row = await cur.fetchone()
            assert row is not None
            return row

    async def get_latest_raw_artifact(
        self,
        *,
        source: str,
        artifact_type: str,
        entity_key: str,
    ) -> RawArtifactRecord | None:
        query = f"""
            SELECT {_ARTIFACT_COLUMNS}
            FROM ingestion.raw_artifact
            WHERE source = %(source)s
              AND artifact_type = %(artifact_type)s
              AND entity_key = %(entity_key)s
            ORDER BY fetched_at DESC
            LIMIT 1
        """
        async with self._conn.cursor(row_factory=pydantic_row(RawArtifactRecord)) as cur:
            await cur.execute(
                query,
                {
                    "source": source,
                    "artifact_type": artifact_type,
                    "entity_key": entity_key,
                },
            )
            return await cur.fetchone()

    async def list_latest_raw_artifacts_by_type(
        self,
        *,
        source: str,
        artifact_type: str,
        entity_keys: Sequence[str] | None = None,
    ) -> list[RawArtifactRecord]:
        params: dict[str, Any] = {"source": source, "artifact_type": artifact_type}
        key_clause = ""
        if entity_keys is not None:
            params["entity_keys"] = list(entity_keys)
            key_clause = "AND entity_key = ANY(%(entity_keys)s::text[])"
        query = f"""
            SELECT DISTINCT ON (entity_key) {_ARTIFACT_COLUMNS}
            FROM ingestion.raw_artifact
            WHERE source = %(source)s
              AND artifact_type = %(artifact_type)s
              {key_clause}
            ORDER BY entity_key ASC, fetched_at DESC
        """
        async with self._conn.cursor(row_factory=pydantic_row(RawArtifactRecord)) as cur:
            await cur.execute(query, params)
            return await cur.fetchall()

    async def list_raw_artifacts_by_type(
        self,
        *,
        artifact_type: str,
        source: str | None = None,
    ) -> list[RawArtifactRecord]:
        """List all archived raw artifacts of a given type in chronological fetch order."""
        clauses = ["artifact_type = %(artifact_type)s"]
        params: dict[str, Any] = {"artifact_type": artifact_type}
        if source is not None:
            clauses.append("source = %(source)s")
            params["source"] = source
        where_sql = " AND ".join(clauses)
        query = f"""
            SELECT {_ARTIFACT_COLUMNS}
            FROM ingestion.raw_artifact
            WHERE {where_sql}
            ORDER BY fetched_at ASC, artifact_id ASC
        """
        async with self._conn.cursor(row_factory=pydantic_row(RawArtifactRecord)) as cur:
            await cur.execute(query, params)
            return await cur.fetchall()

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
