"""Batch/CLI orchestrator for corporate action file archival, raw-store replay, and schema bootstrap."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

from sw.ingestion.config import IngestionSettings
from sw.ingestion.corporate_actions.loader import (
    load_corporate_action_file,
    parse_corporate_action_bytes,
)
from sw.ingestion.enums import IngestionMode, IngestionScope, RunStatus
from sw.ingestion.models import QuarantineEvent
from sw.ingestion.persistence.artifact_repo import RawArtifactRepository
from sw.ingestion.persistence.run_repo import IngestionRunRepository
from sw.ingestion.persistence.schema import ensure_corporate_actions_schema
from sw.ingestion.pipeline.live_source import archive_raw_payload
from sw.ingestion.raw_store.base import RawArtifactStore
from sw.ingestion.raw_store.local import LocalRawArtifactStore
from sw.security_master.database.db.postgres import PostgresClient
from sw.security_master.domain.models.corporate_action import (
    CorporateActionApplyOptions,
    CorporateActionEventInput,
    CorporateActionOutcome,
)
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services.corporate_actions import (
    CorporateActionPlanner,
    CorporateActionReplayRunner,
    CorporateActionReplaySummary,
    CorporateActionRunMetrics,
    CorporateActionService,
)

logger = logging.getLogger(__name__)


def _quarantine_to_dicts(events: Sequence[QuarantineEvent]) -> list[dict[str, Any]]:
    return [
        {
            "source": q.source,
            "entity_key": q.entity_key,
            "stage": str(q.stage),
            "severity": str(q.severity),
            "failure_code": q.failure_code,
            "detail": q.detail,
            "payload_json": q.payload_json,
        }
        for q in events
    ]


class CorporateActionReplayOrchestrator:
    """Ingestion-layer adapter combining raw artifact archival/loading with CorporateActionReplayRunner."""

    PIPELINE_NAME = CorporateActionReplayRunner.PIPELINE_NAME
    ARTIFACT_TYPE = "corporate_actions_batch"

    def __init__(
        self,
        postgres: PostgresClient | None = None,
        settings: IngestionSettings | None = None,
        *,
        raw_store: RawArtifactStore | None = None,
        service: CorporateActionService | None = None,
        planner: CorporateActionPlanner | None = None,
        runner: CorporateActionReplayRunner | None = None,
    ) -> None:
        self._postgres = postgres
        self._settings = settings or IngestionSettings()
        self._raw_store = raw_store or LocalRawArtifactStore(
            self._settings.ingestion_raw_store_dir
        )
        self._runner = runner or CorporateActionReplayRunner(
            service=service,
            planner=planner,
        )

    def _require_postgres(self) -> PostgresClient:
        if self._postgres is None:
            raise RuntimeError("PostgresClient is required for pool-backed orchestrator calls")
        return self._postgres

    async def ensure_schema(self) -> None:
        """Apply idempotent 003 + 004 DDL to the connected PostgreSQL database."""
        pg = self._require_postgres()
        async with pg.connection() as conn, conn.transaction():
            await ensure_corporate_actions_schema(conn)

    async def apply_single_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        event: CorporateActionEventInput,
        *,
        options: CorporateActionApplyOptions | None = None,
        raw_artifact_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> CorporateActionOutcome:
        """Apply one corporate action inside an existing UoW (supports dry_run via savepoint)."""
        return await self._runner.apply_single_in_uow(
            uow,
            event,
            options=options,
            raw_artifact_id=raw_artifact_id,
            run_id=run_id,
        )

    async def replay_events_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        events: Sequence[CorporateActionEventInput],
        *,
        mode: IngestionMode = IngestionMode.REPLAY,
        scope: IngestionScope = IngestionScope.FULL,
        as_of_date: date | None = None,
        options: CorporateActionApplyOptions | None = None,
        atomic_batch: bool = False,
        raw_artifact_id: UUID | None = None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None = None,
    ) -> CorporateActionReplaySummary:
        """Plan and execute events inside a caller-managed UoW."""
        return await self._runner.replay_events_in_uow(
            uow,
            events,
            mode=str(mode),
            scope=str(scope),
            as_of_date=as_of_date,
            options=options,
            atomic_batch=atomic_batch,
            raw_artifact_id=raw_artifact_id,
            artifact_id_by_event_key=artifact_id_by_event_key,
        )

    async def apply_single(
        self,
        event: CorporateActionEventInput,
        *,
        options: CorporateActionApplyOptions | None = None,
        raw_artifact_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> CorporateActionOutcome:
        """Apply one corporate action atomically with ledger idempotency & drift detection."""
        pg = self._require_postgres()
        async with SecurityMasterUnitOfWork(pg) as uow:
            return await self._runner.apply_single_in_uow(
                uow,
                event,
                options=options,
                raw_artifact_id=raw_artifact_id,
                run_id=run_id,
            )

    async def replay_events(
        self,
        events: Sequence[CorporateActionEventInput],
        *,
        mode: IngestionMode = IngestionMode.REPLAY,
        scope: IngestionScope = IngestionScope.FULL,
        as_of_date: date | None = None,
        options: CorporateActionApplyOptions | None = None,
        atomic_batch: bool = False,
        raw_artifact_id: UUID | None = None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None = None,
        pre_quarantine: Sequence[QuarantineEvent] = (),
    ) -> CorporateActionReplaySummary:
        """Plan and execute corporate action events in deterministic chronological order."""
        return await self._runner.replay_events_with_pool(
            self._require_postgres(),
            events,
            mode=str(mode),
            scope=str(scope),
            as_of_date=as_of_date,
            options=options,
            atomic_batch=atomic_batch,
            raw_artifact_id=raw_artifact_id,
            artifact_id_by_event_key=artifact_id_by_event_key,
            pre_quarantine=_quarantine_to_dicts(pre_quarantine),
        )

    async def apply_file(
        self,
        file_path: Path,
        *,
        source: str | None = None,
        mode: IngestionMode = IngestionMode.INCREMENTAL,
        options: CorporateActionApplyOptions | None = None,
        atomic_batch: bool = False,
    ) -> CorporateActionReplaySummary:
        """Archive a JSON/NDJSON/CSV corporate action file, parse it, and replay chronologically."""
        opts = options or CorporateActionApplyOptions()
        raw_bytes, events, parse_quarantine = load_corporate_action_file(
            file_path,
            default_source=source,
        )
        effective_source = source or (events[0].source if events else "corporate_actions")

        if opts.dry_run:
            return await self.replay_events(
                events,
                mode=mode,
                scope=IngestionScope.FULL,
                options=opts,
                atomic_batch=atomic_batch,
                pre_quarantine=parse_quarantine,
            )

        pg = self._require_postgres()
        async with pg.connection() as conn, conn.transaction():
            archive_run = await IngestionRunRepository(conn).create_run(
                pipeline_name=self.PIPELINE_NAME,
                mode=mode,
                scope=IngestionScope.FULL,
                as_of_date=max((ev.effective_date for ev in events), default=date.today()),
                config_json={
                    "file_name": file_path.name,
                    "source": effective_source,
                    "atomic_batch": atomic_batch,
                    "allow_historical_splice": opts.allow_historical_splice,
                    "event_count": len(events),
                },
            )

        try:
            raw_artifact_id, _ = await archive_raw_payload(
                pg,
                self._raw_store,
                run_id=archive_run.run_id,
                source=effective_source,
                artifact_type=self.ARTIFACT_TYPE,
                entity_key=file_path.name,
                payload=raw_bytes,
            )
        except Exception as exc:
            logger.exception("Failed to archive corporate action file %s", file_path)
            async with pg.connection() as conn, conn.transaction():
                await IngestionRunRepository(conn).finish_run(
                    archive_run.run_id,
                    status=RunStatus.FAILED,
                    metrics=CorporateActionRunMetrics().to_dict(),
                    error_summary=f"Raw artifact archival failed: {exc}",
                )
            raise

        return await self._runner.replay_events_with_pool(
            pg,
            events,
            run_id=archive_run.run_id,
            mode=str(mode),
            scope=str(IngestionScope.FULL),
            options=opts,
            atomic_batch=atomic_batch,
            raw_artifact_id=raw_artifact_id,
            pre_quarantine=_quarantine_to_dicts(parse_quarantine),
        )

    async def replay_from_raw_store(
        self,
        *,
        source: str | None = None,
        from_date: date | None = None,
        to_date: date | None = None,
        options: CorporateActionApplyOptions | None = None,
        atomic_batch: bool = False,
    ) -> CorporateActionReplaySummary:
        """Deterministically replay archived corporate_actions_batch artifacts with zero HTTP."""
        if from_date is not None and to_date is not None and from_date > to_date:
            raise ValueError(f"from_date ({from_date}) cannot be after to_date ({to_date})")

        async with self._require_postgres().connection() as conn:
            artifacts = await RawArtifactRepository(conn).list_raw_artifacts_by_type(
                artifact_type=self.ARTIFACT_TYPE,
                source=source,
            )

        all_events: list[CorporateActionEventInput] = []
        all_quarantine: list[QuarantineEvent] = []
        artifact_id_by_event_key: dict[tuple[str, str], UUID] = {}
        for art in artifacts:
            raw_bytes = self._raw_store.get(art.storage_uri)
            parsed, q_events = parse_corporate_action_bytes(
                raw_bytes,
                filename=art.entity_key,
                default_source=art.source,
            )
            for ev in parsed:
                if from_date is not None and ev.effective_date < from_date:
                    continue
                if to_date is not None and ev.effective_date > to_date:
                    continue
                all_events.append(ev)
                artifact_id_by_event_key[(ev.source, ev.resolved_external_event_id())] = (
                    art.artifact_id
                )
            all_quarantine.extend(q_events)

        scope = (
            IngestionScope.SUBSET
            if (source is not None or from_date is not None or to_date is not None)
            else IngestionScope.FULL
        )
        return await self.replay_events(
            all_events,
            mode=IngestionMode.REPLAY,
            scope=scope,
            options=options,
            atomic_batch=atomic_batch,
            artifact_id_by_event_key=artifact_id_by_event_key,
            pre_quarantine=all_quarantine,
        )
