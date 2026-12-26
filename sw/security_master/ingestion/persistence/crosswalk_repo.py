"""Async repository for ingestion.issuer_sync_state and ingestion.source_entity_map."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from sw.core.database.rows import pydantic_row
from sw.security_master.ingestion.persistence.records import (
    IssuerSyncStateRecord,
    SourceEntityMapRecord,
)

_ENTITY_MAP_COLUMNS = (
    "source, entity_type, external_key, internal_id, metadata_json, "
    "first_seen_run_id, last_seen_run_id, created_at, updated_at"
)


class CrosswalkRepository:
    """Data access layer for per-issuer sync fingerprints and external-to-internal crosswalks."""

    def __init__(self, conn: AsyncConnection[Any]) -> None:
        self._conn = conn

    async def get_issuer_sync_state(
        self,
        *,
        source: str,
        cik: str,
    ) -> IssuerSyncStateRecord | None:
        query = """
            SELECT
                source, cik, input_fingerprint_sha256, parser_version,
                filings_backfilled, last_run_id, last_synced_at
            FROM ingestion.issuer_sync_state
            WHERE source = %(source)s AND cik = %(cik)s
        """
        async with self._conn.cursor(row_factory=pydantic_row(IssuerSyncStateRecord)) as cur:
            await cur.execute(query, {"source": source, "cik": cik})
            return await cur.fetchone()

    async def upsert_issuer_sync_state(
        self,
        *,
        source: str,
        cik: str,
        input_fingerprint_sha256: str,
        parser_version: str,
        filings_backfilled: bool,
        last_run_id: UUID,
    ) -> None:
        query = """
            INSERT INTO ingestion.issuer_sync_state (
                source, cik, input_fingerprint_sha256, parser_version,
                filings_backfilled, last_run_id, last_synced_at
            )
            VALUES (
                %(source)s, %(cik)s, %(input_fingerprint_sha256)s, %(parser_version)s,
                %(filings_backfilled)s, %(last_run_id)s, now()
            )
            ON CONFLICT (source, cik) DO UPDATE
            SET input_fingerprint_sha256 = EXCLUDED.input_fingerprint_sha256,
                parser_version = EXCLUDED.parser_version,
                filings_backfilled = (
                    ingestion.issuer_sync_state.filings_backfilled OR EXCLUDED.filings_backfilled
                ),
                last_run_id = EXCLUDED.last_run_id,
                last_synced_at = now()
            WHERE ingestion.issuer_sync_state.input_fingerprint_sha256
                    IS DISTINCT FROM EXCLUDED.input_fingerprint_sha256
               OR ingestion.issuer_sync_state.parser_version
                    IS DISTINCT FROM EXCLUDED.parser_version
               OR (
                    NOT ingestion.issuer_sync_state.filings_backfilled
                    AND EXCLUDED.filings_backfilled
                )
        """
        async with self._conn.cursor() as cur:
            await cur.execute(
                query,
                {
                    "source": source,
                    "cik": cik,
                    "input_fingerprint_sha256": input_fingerprint_sha256,
                    "parser_version": parser_version,
                    "filings_backfilled": filings_backfilled,
                    "last_run_id": last_run_id,
                },
            )

    async def get_entity_map(
        self,
        *,
        source: str,
        entity_type: str,
        external_key: str,
    ) -> SourceEntityMapRecord | None:
        query = f"""
            SELECT {_ENTITY_MAP_COLUMNS}
            FROM ingestion.source_entity_map
            WHERE source = %(source)s
              AND entity_type = %(entity_type)s
              AND external_key = %(external_key)s
        """
        async with self._conn.cursor(row_factory=pydantic_row(SourceEntityMapRecord)) as cur:
            await cur.execute(
                query,
                {
                    "source": source,
                    "entity_type": entity_type,
                    "external_key": external_key,
                },
            )
            return await cur.fetchone()

    async def upsert_entity_map(
        self,
        *,
        source: str,
        entity_type: str,
        external_key: str,
        internal_id: UUID,
        run_id: UUID,
        metadata_json: dict[str, Any] | None = None,
    ) -> None:
        """Idempotently register a source crosswalk entry with zero updated_at churn on no-op."""
        meta_payload = metadata_json or {}
        query = """
            INSERT INTO ingestion.source_entity_map (
                source, entity_type, external_key, internal_id,
                metadata_json, first_seen_run_id, last_seen_run_id
            )
            VALUES (
                %(source)s, %(entity_type)s, %(external_key)s, %(internal_id)s,
                %(metadata_json)s, %(run_id)s, %(run_id)s
            )
            ON CONFLICT (source, entity_type, external_key) DO UPDATE
            SET internal_id = EXCLUDED.internal_id,
                metadata_json = ingestion.source_entity_map.metadata_json || EXCLUDED.metadata_json,
                last_seen_run_id = EXCLUDED.last_seen_run_id
            WHERE ingestion.source_entity_map.internal_id IS DISTINCT FROM EXCLUDED.internal_id
               OR (
                    EXCLUDED.metadata_json <> '{}'::jsonb
                    AND ingestion.source_entity_map.metadata_json
                        IS DISTINCT FROM (
                            ingestion.source_entity_map.metadata_json || EXCLUDED.metadata_json
                        )
                )
        """
        async with self._conn.cursor() as cur:
            await cur.execute(
                query,
                {
                    "source": source,
                    "entity_type": entity_type,
                    "external_key": external_key,
                    "internal_id": internal_id,
                    "metadata_json": Jsonb(meta_payload),
                    "run_id": run_id,
                },
            )

    async def list_mapped_external_keys(
        self,
        *,
        source: str,
        entity_type: str,
    ) -> list[tuple[str, UUID]]:
        query = """
            SELECT external_key, internal_id
            FROM ingestion.source_entity_map
            WHERE source = %(source)s AND entity_type = %(entity_type)s
            ORDER BY external_key ASC
        """
        async with self._conn.cursor(row_factory=dict_row) as cur:
            await cur.execute(query, {"source": source, "entity_type": entity_type})
            rows = await cur.fetchall()
        return [(str(r["external_key"]), r["internal_id"]) for r in rows]
