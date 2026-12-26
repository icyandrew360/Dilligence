"""Corporate actions ingestion pipeline for file archival, raw-store replay, and schema bootstrap."""

from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from uuid import UUID

from sw.core.audit.enums import IngestionMode, IngestionScope, RunStatus
from sw.core.audit.models import QuarantineEvent
from sw.core.audit.run_repo import RunAuditRepository
from sw.core.database.postgres import PostgresClient
from sw.core.ingestion.raw_store import (
    LocalRawArtifactStore,
    RawArtifactRepository,
    RawArtifactStore,
    archive_raw_payload,
)
from sw.security_master.application.corporate_actions import (
    CorporateActionApplicationService,
)
from sw.security_master.application.dto import (
    CorporateActionReplaySummary,
    CorporateActionRunMetrics,
)
from sw.security_master.domain.models.corporate_action import (
    CorporateActionApplyOptions,
    CorporateActionEventInput,
)
from sw.security_master.ingestion.config import IngestionSettings
from sw.security_master.ingestion.normalization.corporate_actions_parser import (
    load_corporate_action_file,
    parse_corporate_action_bytes,
)
from sw.security_master.ingestion.storage.schema import ensure_corporate_actions_schema

logger = logging.getLogger(__name__)


class CorporateActionsPipeline:
    """File-archival and raw-store replay pipeline delegating execution to application layer."""

    PIPELINE_NAME = CorporateActionApplicationService.PIPELINE_NAME
    ARTIFACT_TYPE = "corporate_actions_batch"

    def __init__(
        self,
        postgres: PostgresClient,
        settings: IngestionSettings | None = None,
        *,
        raw_store: RawArtifactStore | None = None,
        service: CorporateActionApplicationService | None = None,
    ) -> None:
        self._postgres = postgres
        self._settings = settings or IngestionSettings()
        self._raw_store = raw_store or LocalRawArtifactStore(
            self._settings.ingestion_raw_store_dir
        )
        self._service = service or CorporateActionApplicationService(postgres)

    @property
    def service(self) -> CorporateActionApplicationService:
        """Return the underlying CorporateActionApplicationService."""
        return self._service

    async def ensure_schema(self) -> None:
        """Apply idempotent 003 + 004 DDL to the connected PostgreSQL database."""
        async with self._postgres.connection() as conn, conn.transaction():
            await ensure_corporate_actions_schema(conn)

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
            return await self._service.replay_batch(
                events,
                mode=mode,
                scope=IngestionScope.FULL,
                options=opts,
                atomic_batch=atomic_batch,
                pre_quarantine=parse_quarantine,
            )

        async with self._postgres.connection() as conn, conn.transaction():
            archive_run = await RunAuditRepository(conn).create_run(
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
                self._postgres,
                self._raw_store,
                run_id=archive_run.run_id,
                source=effective_source,
                artifact_type=self.ARTIFACT_TYPE,
                entity_key=file_path.name,
                payload=raw_bytes,
            )
        except Exception as exc:
            logger.exception("Failed to archive corporate action file %s", file_path)
            async with self._postgres.connection() as conn, conn.transaction():
                await RunAuditRepository(conn).finish_run(
                    archive_run.run_id,
                    status=RunStatus.FAILED,
                    metrics=CorporateActionRunMetrics().to_dict(),
                    error_summary=f"Raw artifact archival failed: {exc}",
                )
            raise

        return await self._service.replay_batch(
            events,
            run_id=archive_run.run_id,
            mode=mode,
            scope=IngestionScope.FULL,
            options=opts,
            atomic_batch=atomic_batch,
            raw_artifact_id=raw_artifact_id,
            pre_quarantine=parse_quarantine,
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

        async with self._postgres.connection() as conn:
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
        return await self._service.replay_batch(
            all_events,
            mode=IngestionMode.REPLAY,
            scope=scope,
            options=options,
            atomic_batch=atomic_batch,
            artifact_id_by_event_key=artifact_id_by_event_key,
            pre_quarantine=all_quarantine,
        )
