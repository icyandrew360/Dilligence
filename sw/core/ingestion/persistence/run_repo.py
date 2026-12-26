"""Async repository for ingestion.ingestion_run and ingestion.quarantine_record."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, Protocol
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from sw.core.database.rows import pydantic_row
from sw.core.ingestion.enums import IngestionMode, IngestionScope, QuarantineSeverity, RunStatus
from sw.core.ingestion.models import QuarantineEvent
from sw.core.ingestion.persistence.records import IngestionRunRecord, QuarantineRecord
from sw.core.ingestion.persistence.schema import ensure_ingestion_schema

_RUN_COLUMNS = (
    "run_id, pipeline_name, mode, scope, status, as_of_date, "
    "config_json, metrics_json, started_at, completed_at, error_summary"
)
_QUARANTINE_COLUMNS = (
    "quarantine_id, run_id, source, entity_key, stage, severity, "
    "failure_code, detail, payload_json, created_at, resolved_at"
)


class SupportsMetricsDict(Protocol):
    """Protocol for pipeline metrics containers convertible to JSON-serializable dicts."""

    def to_dict(self) -> dict[str, Any]: ...


class IngestionRunRepository:
    """Data access layer for pipeline run logs and quarantine anomaly records."""

    def __init__(self, conn: AsyncConnection[Any]) -> None:
        self._conn = conn

    async def ensure_schema(self) -> None:
        """Apply idempotent 003_ingestion_metadata.sql DDL to the connected database."""
        await ensure_ingestion_schema(self._conn)

    async def create_run(
        self,
        *,
        pipeline_name: str,
        mode: IngestionMode | str,
        scope: IngestionScope | str,
        as_of_date: date,
        config_json: dict[str, Any] | None = None,
    ) -> IngestionRunRecord:
        query = f"""
            INSERT INTO ingestion.ingestion_run (
                pipeline_name, mode, scope, status, as_of_date, config_json
            )
            VALUES (%(pipeline_name)s, %(mode)s, %(scope)s, 'running', %(as_of_date)s, %(config_json)s)
            RETURNING {_RUN_COLUMNS}
        """
        async with self._conn.cursor(row_factory=pydantic_row(IngestionRunRecord)) as cur:
            await cur.execute(
                query,
                {
                    "pipeline_name": pipeline_name,
                    "mode": str(mode),
                    "scope": str(scope),
                    "as_of_date": as_of_date,
                    "config_json": Jsonb(config_json or {}),
                },
            )
            row = await cur.fetchone()
            assert row is not None
            return row

    async def finish_run(
        self,
        run_id: UUID,
        *,
        status: RunStatus | str,
        metrics: SupportsMetricsDict | Mapping[str, Any],
        error_summary: str | None = None,
    ) -> IngestionRunRecord:
        metrics_payload = (
            dict(metrics) if isinstance(metrics, Mapping) else metrics.to_dict()
        )
        query = f"""
            UPDATE ingestion.ingestion_run
            SET status = %(status)s,
                metrics_json = %(metrics_json)s,
                completed_at = now(),
                error_summary = %(error_summary)s
            WHERE run_id = %(run_id)s
            RETURNING {_RUN_COLUMNS}
        """
        async with self._conn.cursor(row_factory=pydantic_row(IngestionRunRecord)) as cur:
            await cur.execute(
                query,
                {
                    "run_id": run_id,
                    "status": str(status),
                    "metrics_json": Jsonb(metrics_payload),
                    "error_summary": error_summary,
                },
            )
            row = await cur.fetchone()
            assert row is not None
            return row

    async def list_recent_runs(
        self,
        *,
        pipeline_name: str | None = None,
        limit: int = 20,
    ) -> list[IngestionRunRecord]:
        params: dict[str, Any] = {"limit": limit}
        where_sql = ""
        if pipeline_name is not None:
            params["pipeline_name"] = pipeline_name
            where_sql = "WHERE pipeline_name = %(pipeline_name)s"
        query = f"""
            SELECT {_RUN_COLUMNS}
            FROM ingestion.ingestion_run
            {where_sql}
            ORDER BY started_at DESC
            LIMIT %(limit)s
        """
        async with self._conn.cursor(row_factory=pydantic_row(IngestionRunRecord)) as cur:
            await cur.execute(query, params)
            return await cur.fetchall()

    async def insert_quarantine_records(
        self,
        run_id: UUID,
        events: Sequence[QuarantineEvent],
    ) -> int:
        if not events:
            return 0
        query = """
            INSERT INTO ingestion.quarantine_record (
                run_id, source, entity_key, stage, severity,
                failure_code, detail, payload_json
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """
        async with self._conn.cursor() as cur:
            await cur.executemany(
                query,
                [
                    (
                        run_id,
                        ev.source,
                        ev.entity_key,
                        str(ev.stage),
                        str(ev.severity),
                        ev.failure_code,
                        ev.detail,
                        Jsonb(ev.payload_json),
                    )
                    for ev in events
                ],
            )
        return len(events)

    async def list_quarantine_records(
        self,
        *,
        run_id: UUID | None = None,
        severity: QuarantineSeverity | None = None,
        failure_code: str | None = None,
        limit: int = 100,
    ) -> list[QuarantineRecord]:
        clauses: list[str] = []
        params: dict[str, Any] = {"limit": limit}
        if run_id is not None:
            clauses.append("run_id = %(run_id)s")
            params["run_id"] = run_id
        if severity is not None:
            clauses.append("severity = %(severity)s")
            params["severity"] = str(severity)
        if failure_code is not None:
            clauses.append("failure_code = %(failure_code)s")
            params["failure_code"] = failure_code
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"""
            SELECT {_QUARANTINE_COLUMNS}
            FROM ingestion.quarantine_record
            {where_sql}
            ORDER BY created_at DESC
            LIMIT %(limit)s
        """
        async with self._conn.cursor(row_factory=pydantic_row(QuarantineRecord)) as cur:
            await cur.execute(query, params)
            return await cur.fetchall()
