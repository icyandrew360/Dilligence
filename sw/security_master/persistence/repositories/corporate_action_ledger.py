"""Async repository for corporate action ledger events and affected entities."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any
from uuid import UUID

from psycopg.types.json import Jsonb

from sw.core.database.rows import pydantic_row
from sw.security_master.domain.enums import (
    AffectedEntityType,
    CorporateActionStatus,
    CorporateActionType,
)
from sw.security_master.domain.exceptions import InvalidQueryError
from sw.security_master.domain.models.corporate_action import (
    CorporateActionAffectedEntity,
    CorporateActionAffectedEntityRow,
    CorporateActionLedgerRecord,
)
from sw.security_master.persistence.errors import translate_pg_errors
from sw.security_master.persistence.repositories.base import BaseRepository

_EVENT_COLUMNS = (
    "event_id, source, external_event_id, event_fingerprint_sha256, "
    "action_type, effective_date, announced_date, sequence_no, status, "
    "payload_json, result_json, error_code, error_detail, "
    "raw_artifact_id, run_id, applied_at, created_at, updated_at"
)
_AFFECTED_COLUMNS = "event_id, entity_type, entity_id, role"


class CorporateActionLedgerRepository(BaseRepository):
    """Data access layer for ingestion.corporate_action_event and affected entities."""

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
        return await self._fetch_one(
            query,
            {"source": source, "external_event_id": external_event_id},
            CorporateActionLedgerRecord,
        )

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
        record = await self._fetch_one(query, {"event_id": event_id}, CorporateActionLedgerRecord)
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
        rows = await self._fetch_all(
            query,
            {"event_id": event_id},
            CorporateActionAffectedEntityRow,
        )
        return [
            CorporateActionAffectedEntity(
                entity_type=r.entity_type,
                entity_id=r.entity_id,
                role=r.role,
            )
            for r in rows
        ]

    @staticmethod
    def _build_events_filter_sql(
        *,
        source: str | None = None,
        status: CorporateActionStatus | None = None,
        action_type: CorporateActionType | None = None,
        effective_from: date | None = None,
        effective_to: date | None = None,
        entity_type: AffectedEntityType | None = None,
        entity_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Build shared WHERE clause and params for corporate action event list and count queries."""
        if (entity_type is None) != (entity_id is None):
            raise InvalidQueryError("entity_type and entity_id must be supplied together")
        if effective_from is not None and effective_to is not None and effective_from > effective_to:
            raise InvalidQueryError(
                f"effective_from ({effective_from}) cannot be after effective_to ({effective_to})"
            )

        clauses: list[str] = []
        params: dict[str, Any] = {}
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
        return where_sql, params

    async def count_events(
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
    ) -> int:
        """Count corporate action ledger events matching the exact same filters as list_events."""
        where_sql, params = self._build_events_filter_sql(
            source=source,
            status=status,
            action_type=action_type,
            effective_from=effective_from,
            effective_to=effective_to,
            entity_type=entity_type,
            entity_id=entity_id,
            run_id=run_id,
        )
        query = f"""
            SELECT COUNT(*)
            FROM ingestion.corporate_action_event e
            {where_sql}
        """
        return await self._fetch_count(query, params)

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

        where_sql, params = self._build_events_filter_sql(
            source=source,
            status=status,
            action_type=action_type,
            effective_from=effective_from,
            effective_to=effective_to,
            entity_type=entity_type,
            entity_id=entity_id,
            run_id=run_id,
        )
        params["limit"] = limit
        params["offset"] = offset
        prefixed_cols = ", ".join(f"e.{c.strip()}" for c in _EVENT_COLUMNS.split(","))
        query = f"""
            SELECT {prefixed_cols}
            FROM ingestion.corporate_action_event e
            {where_sql}
            ORDER BY e.effective_date ASC, e.sequence_no ASC, e.created_at ASC, e.event_id ASC
            LIMIT %(limit)s OFFSET %(offset)s
        """
        rows = await self._fetch_all(query, params, CorporateActionLedgerRecord)
        if not rows:
            return []

        event_ids = [r.event_id for r in rows]
        aff_query = f"""
            SELECT {_AFFECTED_COLUMNS}
            FROM ingestion.corporate_action_affected_entity
            WHERE event_id = ANY(%(event_ids)s::uuid[])
            ORDER BY entity_type ASC, role ASC, entity_id ASC
        """
        aff_rows = await self._fetch_all(
            aff_query,
            {"event_ids": event_ids},
            CorporateActionAffectedEntityRow,
        )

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
