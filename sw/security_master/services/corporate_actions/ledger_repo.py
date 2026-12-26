"""Async repository for corporate action ledger events, affected entities, and replay run audit."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from sw.security_master.domain.enums import (
    AffectedEntityType,
    CorporateActionRunStatus,
    CorporateActionStatus,
    CorporateActionType,
)
from sw.security_master.domain.exceptions import InvalidQueryError, translate_pg_errors
from sw.security_master.domain.models.base import DomainModel
from sw.security_master.domain.models.corporate_action import CorporateActionAffectedEntity
from sw.security_master.domain.repositories.base import pydantic_row

_EVENT_COLUMNS = (
    "event_id, source, external_event_id, event_fingerprint_sha256, "
    "action_type, effective_date, announced_date, sequence_no, status, "
    "payload_json, result_json, error_code, error_detail, "
    "raw_artifact_id, run_id, applied_at, created_at, updated_at"
)
_AFFECTED_COLUMNS = "event_id, entity_type, entity_id, role"


class CorporateActionAffectedEntityRow(CorporateActionAffectedEntity):
    """Persisted row from ingestion.corporate_action_affected_entity."""

    event_id: UUID


class CorporateActionLedgerRecord(DomainModel):
    """Persisted row from ingestion.corporate_action_event."""

    event_id: UUID
    source: str
    external_event_id: str
    event_fingerprint_sha256: str
    action_type: CorporateActionType
    effective_date: date
    announced_date: date | None = None
    sequence_no: int = 0
    status: CorporateActionStatus
    payload_json: dict[str, Any]
    result_json: dict[str, Any]
    error_code: str | None = None
    error_detail: str | None = None
    raw_artifact_id: UUID | None = None
    run_id: UUID | None = None
    applied_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    affected_entities: tuple[CorporateActionAffectedEntity, ...] = ()


class CorporateActionLedgerRepository:
    """Data access layer for ingestion.corporate_action_event, affected entities, and run audit."""

    def __init__(self, conn: AsyncConnection[Any]) -> None:
        self._conn = conn

    async def get_by_source_key(
        self,
        *,
        source: str,
        external_event_id: str,
        for_update: bool = False,
    ) -> CorporateActionLedgerRecord | None:
        lock_sql = " FOR UPDATE" if for_update else ""
        query = f"""
            SELECT {_EVENT_COLUMNS}
            FROM ingestion.corporate_action_event
            WHERE source = %(source)s
              AND external_event_id = %(external_event_id)s
            {lock_sql}
        """
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=pydantic_row(CorporateActionLedgerRecord)) as cur,
        ):
            await cur.execute(
                query,
                {"source": source, "external_event_id": external_event_id},
            )
            return await cur.fetchone()

    async def get_event(
        self,
        event_id: UUID,
        *,
        include_affected: bool = True,
    ) -> CorporateActionLedgerRecord | None:
        query = f"""
            SELECT {_EVENT_COLUMNS}
            FROM ingestion.corporate_action_event
            WHERE event_id = %(event_id)s
        """
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=pydantic_row(CorporateActionLedgerRecord)) as cur,
        ):
            await cur.execute(query, {"event_id": event_id})
            record = await cur.fetchone()
        if record is None or not include_affected:
            return record
        affected = await self.list_affected_entities(event_id)
        return record.model_copy(update={"affected_entities": tuple(affected)})

    async def upsert_event_outcome(
        self,
        *,
        source: str,
        external_event_id: str,
        event_fingerprint_sha256: str,
        action_type: CorporateActionType,
        effective_date: date,
        announced_date: date | None,
        sequence_no: int,
        status: CorporateActionStatus,
        payload_json: dict[str, Any],
        result_json: dict[str, Any] | None = None,
        error_code: str | None = None,
        error_detail: str | None = None,
        raw_artifact_id: UUID | None = None,
        run_id: UUID | None = None,
        mark_applied_at: bool = False,
        affected_entities: Sequence[CorporateActionAffectedEntity] = (),
    ) -> CorporateActionLedgerRecord:
        """Insert or update a corporate action ledger record and replace its affected links."""
        query = f"""
            INSERT INTO ingestion.corporate_action_event (
                source,
                external_event_id,
                event_fingerprint_sha256,
                action_type,
                effective_date,
                announced_date,
                sequence_no,
                status,
                payload_json,
                result_json,
                error_code,
                error_detail,
                raw_artifact_id,
                run_id,
                applied_at
            )
            VALUES (
                %(source)s,
                %(external_event_id)s,
                %(event_fingerprint_sha256)s,
                %(action_type)s,
                %(effective_date)s,
                %(announced_date)s,
                %(sequence_no)s,
                %(status)s,
                %(payload_json)s,
                %(result_json)s,
                %(error_code)s,
                %(error_detail)s,
                %(raw_artifact_id)s,
                %(run_id)s,
                CASE WHEN %(mark_applied_at)s THEN now() ELSE NULL END
            )
            ON CONFLICT (source, external_event_id)
            DO UPDATE SET
                event_fingerprint_sha256 = EXCLUDED.event_fingerprint_sha256,
                action_type = EXCLUDED.action_type,
                effective_date = EXCLUDED.effective_date,
                announced_date = EXCLUDED.announced_date,
                sequence_no = EXCLUDED.sequence_no,
                status = EXCLUDED.status,
                payload_json = EXCLUDED.payload_json,
                result_json = EXCLUDED.result_json,
                error_code = EXCLUDED.error_code,
                error_detail = EXCLUDED.error_detail,
                raw_artifact_id = COALESCE(
                    EXCLUDED.raw_artifact_id,
                    ingestion.corporate_action_event.raw_artifact_id
                ),
                run_id = COALESCE(EXCLUDED.run_id, ingestion.corporate_action_event.run_id),
                applied_at = CASE
                    WHEN %(mark_applied_at)s THEN now()
                    ELSE ingestion.corporate_action_event.applied_at
                END
            RETURNING {_EVENT_COLUMNS}
        """
        async with translate_pg_errors():
            async with self._conn.cursor(
                row_factory=pydantic_row(CorporateActionLedgerRecord)
            ) as cur:
                await cur.execute(
                    query,
                    {
                        "source": source,
                        "external_event_id": external_event_id,
                        "event_fingerprint_sha256": event_fingerprint_sha256,
                        "action_type": str(action_type),
                        "effective_date": effective_date,
                        "announced_date": announced_date,
                        "sequence_no": sequence_no,
                        "status": str(status),
                        "payload_json": Jsonb(payload_json),
                        "result_json": Jsonb(result_json or {}),
                        "error_code": error_code,
                        "error_detail": error_detail,
                        "raw_artifact_id": raw_artifact_id,
                        "run_id": run_id,
                        "mark_applied_at": mark_applied_at,
                    },
                )
                row = await cur.fetchone()
                assert row is not None

            deduped = tuple(dict.fromkeys(affected_entities))
            await self.replace_affected_entities(row.event_id, deduped)
            return row.model_copy(update={"affected_entities": deduped})

    async def replace_affected_entities(
        self,
        event_id: UUID,
        entities: Sequence[CorporateActionAffectedEntity],
    ) -> int:
        """Atomically replace all affected entity provenance rows for event_id."""
        deduped = list(dict.fromkeys(entities))
        async with translate_pg_errors(), self._conn.cursor() as cur:
            await cur.execute(
                "DELETE FROM ingestion.corporate_action_affected_entity WHERE event_id = %s",
                (event_id,),
            )
            if deduped:
                await cur.executemany(
                    """
                    INSERT INTO ingestion.corporate_action_affected_entity (
                        event_id, entity_type, entity_id, role
                    )
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (event_id, entity_type, entity_id, role) DO NOTHING
                    """,
                    [(event_id, str(e.entity_type), e.entity_id, str(e.role)) for e in deduped],
                )
        return len(deduped)

    async def record_affected_entities(
        self,
        event_id: UUID,
        entities: Sequence[CorporateActionAffectedEntity],
    ) -> int:
        """Idempotently attach affected entity provenance rows to event_id."""
        if not entities:
            return 0
        deduped = list(dict.fromkeys(entities))
        query = """
            INSERT INTO ingestion.corporate_action_affected_entity (
                event_id, entity_type, entity_id, role
            )
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (event_id, entity_type, entity_id, role) DO NOTHING
        """
        async with translate_pg_errors(), self._conn.cursor() as cur:
            await cur.executemany(
                query,
                [(event_id, str(e.entity_type), e.entity_id, str(e.role)) for e in deduped],
            )
        return len(deduped)

    async def list_affected_entities(self, event_id: UUID) -> list[CorporateActionAffectedEntity]:
        query = f"""
            SELECT {_AFFECTED_COLUMNS}
            FROM ingestion.corporate_action_affected_entity
            WHERE event_id = %(event_id)s
            ORDER BY entity_type ASC, role ASC, entity_id ASC
        """
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=pydantic_row(CorporateActionAffectedEntityRow)) as cur,
        ):
            await cur.execute(query, {"event_id": event_id})
            rows = await cur.fetchall()
        return [
            CorporateActionAffectedEntity(
                entity_type=r.entity_type,
                entity_id=r.entity_id,
                role=r.role,
            )
            for r in rows
        ]

    async def list_events(
        self,
        *,
        source: str | None = None,
        status: CorporateActionStatus | None = None,
        action_type: CorporateActionType | None = None,
        effective_from: date | None = None,
        effective_to: date | None = None,
        entity_type: AffectedEntityType | None = None,
        entity_id: UUID | None = None,
        run_id: UUID | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[CorporateActionLedgerRecord]:
        if limit < 1:
            raise InvalidQueryError("limit must be >= 1")
        if offset < 0:
            raise InvalidQueryError("offset must be >= 0")
        if (entity_type is None) != (entity_id is None):
            raise InvalidQueryError("entity_type and entity_id must be supplied together")
        if effective_from is not None and effective_to is not None and effective_from > effective_to:
            raise InvalidQueryError(
                f"effective_from ({effective_from}) cannot be after effective_to ({effective_to})"
            )

        clauses: list[str] = []
        params: dict[str, Any] = {"limit": limit, "offset": offset}
        if source is not None:
            clauses.append("e.source = %(source)s")
            params["source"] = source
        if status is not None:
            clauses.append("e.status = %(status)s")
            params["status"] = str(status)
        if action_type is not None:
            clauses.append("e.action_type = %(action_type)s")
            params["action_type"] = str(action_type)
        if effective_from is not None:
            clauses.append("e.effective_date >= %(effective_from)s")
            params["effective_from"] = effective_from
        if effective_to is not None:
            clauses.append("e.effective_date <= %(effective_to)s")
            params["effective_to"] = effective_to
        if run_id is not None:
            clauses.append("e.run_id = %(run_id)s")
            params["run_id"] = run_id
        if entity_type is not None and entity_id is not None:
            clauses.append(
                """
                EXISTS (
                    SELECT 1
                    FROM ingestion.corporate_action_affected_entity ae
                    WHERE ae.event_id = e.event_id
                      AND ae.entity_type = %(entity_type)s
                      AND ae.entity_id = %(entity_id)s
                )
                """
            )
            params["entity_type"] = str(entity_type)
            params["entity_id"] = entity_id

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        prefixed_cols = ", ".join(f"e.{c.strip()}" for c in _EVENT_COLUMNS.split(","))
        query = f"""
            SELECT {prefixed_cols}
            FROM ingestion.corporate_action_event e
            {where_sql}
            ORDER BY e.effective_date ASC, e.sequence_no ASC, e.created_at ASC, e.event_id ASC
            LIMIT %(limit)s OFFSET %(offset)s
        """
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=pydantic_row(CorporateActionLedgerRecord)) as cur,
        ):
            await cur.execute(query, params)
            rows = await cur.fetchall()

        if not rows:
            return []

        event_ids = [r.event_id for r in rows]
        aff_query = f"""
            SELECT {_AFFECTED_COLUMNS}
            FROM ingestion.corporate_action_affected_entity
            WHERE event_id = ANY(%(event_ids)s::uuid[])
            ORDER BY entity_type ASC, role ASC, entity_id ASC
        """
        async with (
            translate_pg_errors(),
            self._conn.cursor(row_factory=pydantic_row(CorporateActionAffectedEntityRow)) as cur,
        ):
            await cur.execute(aff_query, {"event_ids": event_ids})
            aff_rows = await cur.fetchall()

        by_event: dict[UUID, list[CorporateActionAffectedEntity]] = {}
        for ar in aff_rows:
            by_event.setdefault(ar.event_id, []).append(
                CorporateActionAffectedEntity(
                    entity_type=ar.entity_type,
                    entity_id=ar.entity_id,
                    role=ar.role,
                )
            )
        return [
            r.model_copy(update={"affected_entities": tuple(by_event.get(r.event_id, ()))})
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Lightweight Run & Quarantine Audit Helpers (ingestion_run / quarantine_record)
    # ------------------------------------------------------------------

    async def create_replay_run(
        self,
        *,
        pipeline_name: str,
        mode: str,
        scope: str,
        as_of_date: date,
        config_json: dict[str, Any] | None = None,
    ) -> UUID:
        query = """
            INSERT INTO ingestion.ingestion_run (
                pipeline_name, mode, scope, status, as_of_date, config_json
            )
            VALUES (%(pipeline_name)s, %(mode)s, %(scope)s, 'running', %(as_of_date)s, %(config_json)s)
            RETURNING run_id
        """
        async with translate_pg_errors(), self._conn.cursor() as cur:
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
            return UUID(str(row[0]))

    async def finish_replay_run(
        self,
        run_id: UUID,
        *,
        status: CorporateActionRunStatus | str,
        metrics: dict[str, Any],
        error_summary: str | None = None,
    ) -> None:
        query = """
            UPDATE ingestion.ingestion_run
            SET status = %(status)s,
                metrics_json = %(metrics_json)s,
                completed_at = now(),
                error_summary = %(error_summary)s
            WHERE run_id = %(run_id)s
        """
        async with translate_pg_errors(), self._conn.cursor() as cur:
            await cur.execute(
                query,
                {
                    "run_id": run_id,
                    "status": str(status),
                    "metrics_json": Jsonb(metrics),
                    "error_summary": error_summary,
                },
            )

    async def insert_quarantine_entry(
        self,
        *,
        run_id: UUID,
        source: str,
        entity_key: str,
        stage: str,
        severity: str,
        failure_code: str,
        detail: str,
        payload_json: dict[str, Any],
    ) -> None:
        query = """
            INSERT INTO ingestion.quarantine_record (
                run_id, source, entity_key, stage, severity, failure_code, detail, payload_json
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        """
        async with translate_pg_errors(), self._conn.cursor() as cur:
            await cur.execute(
                query,
                (
                    run_id,
                    source,
                    entity_key,
                    stage,
                    severity,
                    failure_code,
                    detail,
                    Jsonb(payload_json),
                ),
            )

