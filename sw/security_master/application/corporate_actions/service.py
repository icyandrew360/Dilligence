"""Unified CorporateActionApplicationService facade for API, CLI, and ingestion pipelines."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from uuid import UUID

from sw.core.audit.enums import IngestionMode, IngestionScope
from sw.core.audit.models import QuarantineEvent
from sw.core.database.postgres import PostgresClient
from sw.security_master.application.corporate_actions.batch_runner import (
    CorporateActionBatchRunner,
)
from sw.security_master.application.corporate_actions.ledger_executor import (
    CorporateActionLedgerExecutor,
)
from sw.security_master.application.dto import CorporateActionReplaySummary
from sw.security_master.domain.enums import (
    AffectedEntityType,
    CorporateActionStatus,
    CorporateActionType,
)
from sw.security_master.domain.exceptions import EntityNotFoundError
from sw.security_master.domain.models.corporate_action import (
    CorporateActionApplyOptions,
    CorporateActionEventInput,
    CorporateActionLedgerRecord,
    CorporateActionOutcome,
)
from sw.security_master.domain.policies.ca_planner import CorporateActionPlanner
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork


class CorporateActionApplicationService:
    """Single application-layer entry point for applying, replaying, and querying corporate actions."""

    PIPELINE_NAME = CorporateActionBatchRunner.PIPELINE_NAME

    def __init__(
        self,
        postgres: PostgresClient | None = None,
        *,
        executor: CorporateActionLedgerExecutor | None = None,
        batch_runner: CorporateActionBatchRunner | None = None,
        planner: CorporateActionPlanner | None = None,
    ) -> None:
        self._postgres = postgres
        self._executor = executor or CorporateActionLedgerExecutor()
        self._batch_runner = batch_runner or CorporateActionBatchRunner(
            executor=self._executor,
            planner=planner,
        )

    def _require_postgres(self) -> PostgresClient:
        if self._postgres is None:
            raise RuntimeError(
                "PostgresClient is required for pool-backed CorporateActionApplicationService calls"
            )
        return self._postgres

    # ------------------------------------------------------------------
    # Single-event application
    # ------------------------------------------------------------------

    async def apply_single_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        event: CorporateActionEventInput,
        *,
        options: CorporateActionApplyOptions | None = None,
        raw_artifact_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> CorporateActionOutcome:
        """Apply one corporate action inside a caller-managed UoW (supports dry_run)."""
        return await self._executor.apply_single_in_uow(
            uow,
            event,
            options=options,
            raw_artifact_id=raw_artifact_id,
            run_id=run_id,
        )

    async def apply_single(
        self,
        event: CorporateActionEventInput,
        *,
        options: CorporateActionApplyOptions | None = None,
        raw_artifact_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> CorporateActionOutcome:
        """Apply one corporate action atomically in a fresh pool-backed transaction."""
        async with SecurityMasterUnitOfWork(self._require_postgres()) as uow:
            return await self._executor.apply_single_in_uow(
                uow,
                event,
                options=options,
                raw_artifact_id=raw_artifact_id,
                run_id=run_id,
            )

    # ------------------------------------------------------------------
    # Chronological batch replay
    # ------------------------------------------------------------------

    async def replay_batch_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        events: Sequence[CorporateActionEventInput],
        *,
        mode: IngestionMode | str = IngestionMode.REPLAY,
        scope: IngestionScope | str = IngestionScope.FULL,
        as_of_date: date | None = None,
        options: CorporateActionApplyOptions | None = None,
        atomic_batch: bool = False,
        raw_artifact_id: UUID | None = None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None = None,
    ) -> CorporateActionReplaySummary:
        """Plan and execute a batch of corporate actions inside a caller-managed UoW."""
        return await self._batch_runner.replay_in_uow(
            uow,
            events,
            mode=mode,
            scope=scope,
            as_of_date=as_of_date,
            options=options,
            atomic_batch=atomic_batch,
            raw_artifact_id=raw_artifact_id,
            artifact_id_by_event_key=artifact_id_by_event_key,
        )

    async def replay_batch(
        self,
        events: Sequence[CorporateActionEventInput],
        *,
        run_id: UUID | None = None,
        mode: IngestionMode | str = IngestionMode.REPLAY,
        scope: IngestionScope | str = IngestionScope.FULL,
        as_of_date: date | None = None,
        options: CorporateActionApplyOptions | None = None,
        atomic_batch: bool = False,
        raw_artifact_id: UUID | None = None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None = None,
        pre_quarantine: Sequence[QuarantineEvent] = (),
    ) -> CorporateActionReplaySummary:
        """Plan and execute a batch of corporate actions over a pool-backed PostgresClient."""
        return await self._batch_runner.replay_with_pool(
            self._require_postgres(),
            events,
            run_id=run_id,
            mode=mode,
            scope=scope,
            as_of_date=as_of_date,
            options=options,
            atomic_batch=atomic_batch,
            raw_artifact_id=raw_artifact_id,
            artifact_id_by_event_key=artifact_id_by_event_key,
            pre_quarantine=pre_quarantine,
        )

    # ------------------------------------------------------------------
    # Ledger read queries
    # ------------------------------------------------------------------

    async def list_events_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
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
        """List corporate action ledger records inside an active UoW."""
        return await uow.corporate_actions.list_events(
            source=source,
            status=status,
            action_type=action_type,
            effective_from=effective_from,
            effective_to=effective_to,
            entity_type=entity_type,
            entity_id=entity_id,
            run_id=run_id,
            limit=limit,
            offset=offset,
        )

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
        """List corporate action ledger records in a pool-backed read-only transaction."""
        async with SecurityMasterUnitOfWork(
            self._require_postgres(),
            read_only=True,
            repeatable_read=True,
        ) as uow:
            return await self.list_events_in_uow(
                uow,
                source=source,
                status=status,
                action_type=action_type,
                effective_from=effective_from,
                effective_to=effective_to,
                entity_type=entity_type,
                entity_id=entity_id,
                run_id=run_id,
                limit=limit,
                offset=offset,
            )

    async def get_event_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        event_id: UUID,
    ) -> CorporateActionLedgerRecord:
        """Retrieve a single corporate action ledger record inside an active UoW."""
        record = await uow.corporate_actions.get_event(event_id)
        if record is None:
            raise EntityNotFoundError(f"CorporateActionEvent {event_id} not found")
        return record

    async def get_event(self, event_id: UUID) -> CorporateActionLedgerRecord:
        """Retrieve a single corporate action ledger record in a pool-backed read-only UoW."""
        async with SecurityMasterUnitOfWork(
            self._require_postgres(),
            read_only=True,
            repeatable_read=True,
        ) as uow:
            return await self.get_event_in_uow(uow, event_id)
