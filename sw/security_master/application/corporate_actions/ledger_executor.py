"""Single-unit corporate action ledger execution, idempotency, drift checks, and dry-run savepoints."""

from __future__ import annotations

from collections.abc import Mapping
from uuid import UUID

from sw.core.audit.enums import QuarantineSeverity, QuarantineStage
from sw.core.audit.models import QuarantineEvent
from sw.core.audit.run_repo import RunAuditRepository
from sw.security_master.application.corporate_actions.handlers import (
    apply_ticker_swap_group,
    dispatch_event_in_uow,
)
from sw.security_master.application.dto import CorporateActionRunMetrics
from sw.security_master.domain.enums import CorporateActionStatus
from sw.security_master.domain.exceptions import DuplicateEntityError
from sw.security_master.domain.models.corporate_action import (
    CorporateActionApplyOptions,
    CorporateActionEventInput,
    CorporateActionLedgerRecord,
    CorporateActionOutcome,
    TickerChangeEvent,
)
from sw.security_master.domain.policies.ca_planner import PlannedUnit
from sw.security_master.persistence.errors import translate_pg_errors
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork


class DryRunRollback(Exception):
    """Internal sentinel used to roll back a dry-run savepoint cleanly after computing outcomes."""


def artifact_id_for_event(
    event: CorporateActionEventInput,
    default_artifact_id: UUID | None,
    artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None,
) -> UUID | None:
    """Resolve the originating raw_artifact_id for an event, preferring per-event provenance."""
    if artifact_id_by_event_key is not None:
        matched = artifact_id_by_event_key.get(
            (event.source, event.resolved_external_event_id())
        )
        if matched is not None:
            return matched
    return default_artifact_id


class CorporateActionLedgerExecutor:
    """Executes single events and swap groups with ledger idempotency and payload-drift checks."""

    async def apply_single_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        event: CorporateActionEventInput,
        *,
        options: CorporateActionApplyOptions | None = None,
        raw_artifact_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> CorporateActionOutcome:
        """Apply one corporate action inside an active UoW (supports dry_run via savepoint)."""
        opts = options or CorporateActionApplyOptions()
        outcome: CorporateActionOutcome | None = None
        if opts.dry_run:
            try:
                async with uow.savepoint():
                    outcome = await self.execute_single_in_uow(
                        uow,
                        event,
                        options=opts,
                        raw_artifact_id=raw_artifact_id,
                        run_id=run_id,
                    )
                    raise DryRunRollback()
            except DryRunRollback:
                pass
        else:
            outcome = await self.execute_single_in_uow(
                uow,
                event,
                options=opts,
                raw_artifact_id=raw_artifact_id,
                run_id=run_id,
            )
        assert outcome is not None
        return outcome

    async def execute_unit_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        unit: PlannedUnit,
        *,
        options: CorporateActionApplyOptions,
        raw_artifact_id: UUID | None = None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None = None,
        run_id: UUID | None = None,
    ) -> list[CorporateActionOutcome]:
        """Execute a single planned unit (single event or same-day circular ticker swap group)."""
        if unit.kind == "single":
            ev = unit.events[0]
            outcome = await self.execute_single_in_uow(
                uow,
                ev,
                options=options,
                raw_artifact_id=artifact_id_for_event(
                    ev, raw_artifact_id, artifact_id_by_event_key
                ),
                run_id=run_id,
            )
            return [outcome]

        return await self._execute_swap_group_in_uow(
            uow,
            unit,
            options=options,
            raw_artifact_id=raw_artifact_id,
            artifact_id_by_event_key=artifact_id_by_event_key,
            run_id=run_id,
        )

    async def execute_single_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        event: CorporateActionEventInput,
        *,
        options: CorporateActionApplyOptions,
        raw_artifact_id: UUID | None = None,
        run_id: UUID | None = None,
    ) -> CorporateActionOutcome:
        """Apply one event with FOR UPDATE ledger lock, drift detection, and outcome persistence."""
        ledger = uow.corporate_actions
        ext_id = event.resolved_external_event_id()
        fp = event.fingerprint_sha256()

        existing = await ledger.get_by_source_key(
            source=event.source,
            external_event_id=ext_id,
            for_update=True,
        )
        if existing is not None and existing.status == CorporateActionStatus.APPLIED:
            if existing.event_fingerprint_sha256 != fp:
                raise DuplicateEntityError(
                    f"EVENT_PAYLOAD_DRIFT: corporate action ({event.source}, {ext_id}) was "
                    "already applied with a different payload fingerprint",
                    error_code="EVENT_PAYLOAD_DRIFT",
                )
            affected = tuple(await ledger.list_affected_entities(existing.event_id))
            return CorporateActionOutcome(
                event_id=existing.event_id,
                source=event.source,
                external_event_id=ext_id,
                event_fingerprint_sha256=fp,
                action_type=event.action_type,
                effective_date=event.effective_date,
                status=CorporateActionStatus.SKIPPED_NOOP,
                changed=False,
                dry_run=options.dry_run,
                summary=existing.result_json,
                affected_entities=affected,
            )

        out = await dispatch_event_in_uow(uow, event, options=options)
        rec = await ledger.upsert_event_outcome(
            source=event.source,
            external_event_id=ext_id,
            event_fingerprint_sha256=fp,
            action_type=event.action_type,
            effective_date=event.effective_date,
            announced_date=event.announced_date,
            sequence_no=event.sequence_no,
            status=out.status,
            payload_json=event.canonical_payload_dict(),
            result_json=out.summary,
            raw_artifact_id=raw_artifact_id,
            run_id=run_id,
            mark_applied_at=(out.status == CorporateActionStatus.APPLIED),
            affected_entities=out.affected_entities,
        )
        return out.model_copy(update={"event_id": rec.event_id})

    async def record_isolated_failure_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        event: CorporateActionEventInput,
        *,
        run_id: UUID,
        raw_artifact_id: UUID | None,
        error_code: str,
        error_detail: str,
        metrics: CorporateActionRunMetrics,
    ) -> None:
        """Persist a QUARANTINED ledger record and audit quarantine entry inside ``uow``."""
        ledger = uow.corporate_actions
        run_repo = RunAuditRepository(uow.connection)
        ext_id = event.resolved_external_event_id()
        fp = event.fingerprint_sha256()

        existing = await ledger.get_by_source_key(
            source=event.source,
            external_event_id=ext_id,
            for_update=True,
        )
        if existing is None or existing.status != CorporateActionStatus.APPLIED:
            await ledger.upsert_event_outcome(
                source=event.source,
                external_event_id=ext_id,
                event_fingerprint_sha256=fp,
                action_type=event.action_type,
                effective_date=event.effective_date,
                announced_date=event.announced_date,
                sequence_no=event.sequence_no,
                status=CorporateActionStatus.QUARANTINED,
                payload_json=event.canonical_payload_dict(),
                result_json={},
                error_code=error_code,
                error_detail=error_detail,
                raw_artifact_id=raw_artifact_id,
                run_id=run_id,
            )
        metrics.record_quarantine(QuarantineSeverity.ERROR)
        async with translate_pg_errors():
            await run_repo.insert_quarantine_records(
                run_id,
                [
                    QuarantineEvent(
                        source=event.source,
                        entity_key=ext_id,
                        stage=QuarantineStage.PERSIST,
                        severity=QuarantineSeverity.ERROR,
                        failure_code=error_code,
                        detail=error_detail,
                        payload_json=event.canonical_payload_dict(),
                    )
                ],
            )

    async def _execute_swap_group_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        unit: PlannedUnit,
        *,
        options: CorporateActionApplyOptions,
        raw_artifact_id: UUID | None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None,
        run_id: UUID | None,
    ) -> list[CorporateActionOutcome]:
        ledger = uow.corporate_actions
        swap_events: list[TickerChangeEvent] = [
            ev for ev in unit.events if isinstance(ev, TickerChangeEvent)
        ]
        existing_records: list[CorporateActionLedgerRecord | None] = []
        for ev in swap_events:
            rec = await ledger.get_by_source_key(
                source=ev.source,
                external_event_id=ev.resolved_external_event_id(),
                for_update=True,
            )
            existing_records.append(rec)

        applied_count = 0
        for ev, rec in zip(swap_events, existing_records, strict=True):
            fp = ev.fingerprint_sha256()
            if rec is not None and rec.status == CorporateActionStatus.APPLIED:
                if rec.event_fingerprint_sha256 != fp:
                    raise DuplicateEntityError(
                        f"EVENT_PAYLOAD_DRIFT: ({ev.source}, {ev.resolved_external_event_id()}) "
                        "already applied with a different payload fingerprint",
                        error_code="EVENT_PAYLOAD_DRIFT",
                    )
                applied_count += 1

        if applied_count == len(swap_events):
            noop_outcomes: list[CorporateActionOutcome] = []
            for ev, rec in zip(swap_events, existing_records, strict=True):
                assert rec is not None
                affected = tuple(await ledger.list_affected_entities(rec.event_id))
                noop_outcomes.append(
                    CorporateActionOutcome(
                        event_id=rec.event_id,
                        source=ev.source,
                        external_event_id=ev.resolved_external_event_id(),
                        event_fingerprint_sha256=ev.fingerprint_sha256(),
                        action_type=ev.action_type,
                        effective_date=ev.effective_date,
                        status=CorporateActionStatus.SKIPPED_NOOP,
                        changed=False,
                        dry_run=options.dry_run,
                        summary=rec.result_json,
                        affected_entities=affected,
                    )
                )
            return noop_outcomes

        if applied_count > 0:
            raise DuplicateEntityError(
                f"SWAP_GROUP_PARTIAL_APPLIED: {applied_count}/{len(swap_events)} events in the "
                f"same-day ticker swap group on {unit.effective_date} were already applied",
                error_code="SWAP_GROUP_PARTIAL_APPLIED",
            )

        raw_outcomes = await apply_ticker_swap_group(uow, swap_events, options=options)
        persisted: list[CorporateActionOutcome] = []
        for ev, out in zip(swap_events, raw_outcomes, strict=True):
            rec = await ledger.upsert_event_outcome(
                source=ev.source,
                external_event_id=out.external_event_id,
                event_fingerprint_sha256=out.event_fingerprint_sha256,
                action_type=ev.action_type,
                effective_date=ev.effective_date,
                announced_date=ev.announced_date,
                sequence_no=ev.sequence_no,
                status=out.status,
                payload_json=ev.canonical_payload_dict(),
                result_json=out.summary,
                raw_artifact_id=artifact_id_for_event(
                    ev, raw_artifact_id, artifact_id_by_event_key
                ),
                run_id=run_id,
                mark_applied_at=(out.status == CorporateActionStatus.APPLIED),
                affected_entities=out.affected_entities,
            )
            persisted.append(out.model_copy(update={"event_id": rec.event_id}))
        return persisted
