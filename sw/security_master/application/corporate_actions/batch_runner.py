"""Chronological corporate action batch runner with causal barriers and pluggable backends."""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Protocol
from uuid import UUID

from sw.core.audit.enums import (
    IngestionMode,
    IngestionScope,
    QuarantineSeverity,
    QuarantineStage,
    RunStatus,
)
from sw.core.audit.models import QuarantineEvent
from sw.core.audit.run_repo import RunAuditRepository
from sw.core.database.postgres import PostgresClient
from sw.security_master.application.corporate_actions.ledger_executor import (
    CorporateActionLedgerExecutor,
    DryRunRollback,
    artifact_id_for_event,
)
from sw.security_master.application.corporate_actions.resolvers import (
    resolve_entity_causal_keys,
    resolve_listing,
)
from sw.security_master.application.dto import (
    CorporateActionReplaySummary,
    CorporateActionRunMetrics,
)
from sw.security_master.domain.enums import CorporateActionStatus
from sw.security_master.domain.exceptions import SecurityMasterError
from sw.security_master.domain.models.corporate_action import (
    CorporateActionApplyOptions,
    CorporateActionEventInput,
    CorporateActionOutcome,
    TickerChangeEvent,
)
from sw.security_master.domain.policies.ca_causal import (
    causal_keys_for_event,
    classify_error_code,
)
from sw.security_master.domain.policies.ca_planner import (
    CorporateActionPlanner,
    PlannedUnit,
    resolve_venue_ticker_graph,
)
from sw.security_master.persistence.errors import translate_pg_errors
from sw.security_master.persistence.locks import lock_corporate_action_replay
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork

logger = logging.getLogger(__name__)


def _compute_run_status(
    metrics: CorporateActionRunMetrics,
    *,
    has_pre_quarantine: bool = False,
) -> RunStatus:
    has_issues = (
        metrics.events_quarantined > 0
        or metrics.events_failed > 0
        or metrics.events_causal_blocked > 0
        or metrics.quarantine_errors > 0
        or has_pre_quarantine
    )
    return RunStatus.PARTIAL_SUCCESS if has_issues else RunStatus.SUCCEEDED


def _accumulate_unit_outcomes(
    unit: PlannedUnit,
    unit_outcomes: Sequence[CorporateActionOutcome],
    metrics: CorporateActionRunMetrics,
) -> None:
    if unit.kind == "ticker_swap_group" and any(o.changed for o in unit_outcomes):
        metrics.swap_groups_applied += 1
    for out in unit_outcomes:
        metrics.events_seen += 1
        if out.status == CorporateActionStatus.APPLIED:
            metrics.events_applied += 1
            if out.lineage_edge_id is not None:
                metrics.lineage_edges_created += 1
        elif out.status == CorporateActionStatus.SKIPPED_NOOP:
            metrics.events_skipped_noop += 1


def _quarantined_outcome(
    event: CorporateActionEventInput,
    *,
    code: str,
    detail: str,
    dry_run: bool,
) -> CorporateActionOutcome:
    return CorporateActionOutcome(
        source=event.source,
        external_event_id=event.resolved_external_event_id(),
        event_fingerprint_sha256=event.fingerprint_sha256(),
        action_type=event.action_type,
        effective_date=event.effective_date,
        status=CorporateActionStatus.QUARANTINED,
        changed=False,
        dry_run=dry_run,
        error_code=code,
        error_detail=detail,
    )


def _causal_blocked_outcome(
    event: CorporateActionEventInput,
    *,
    dry_run: bool,
) -> CorporateActionOutcome:
    return CorporateActionOutcome(
        source=event.source,
        external_event_id=event.resolved_external_event_id(),
        event_fingerprint_sha256=event.fingerprint_sha256(),
        action_type=event.action_type,
        effective_date=event.effective_date,
        status=CorporateActionStatus.QUARANTINED,
        changed=False,
        dry_run=dry_run,
        error_code="UPSTREAM_CAUSAL_FAILURE",
        error_detail=(
            "Skipped because an earlier corporate action affecting the same target entity "
            "failed in this replay run"
        ),
    )


async def _refine_unscoped_ticker_units_in_uow(
    uow: SecurityMasterUnitOfWork,
    units: Sequence[PlannedUnit],
) -> list[PlannedUnit]:
    """Resolve listing_id/identifier ticker changes against DB to detect hidden chains/swaps."""
    if len(units) <= 1:
        return list(units)
    effective_date = units[0].effective_date
    by_exchange: dict[str, list[tuple[TickerChangeEvent, str]]] = defaultdict(list)
    fallback: list[PlannedUnit] = []

    for unit in units:
        ev = unit.events[0]
        assert isinstance(ev, TickerChangeEvent)
        try:
            lst = await resolve_listing(uow, ev.listing, effective_date)
            active = await uow.listings.get_active_ticker(lst.listing_id)
            from_ticker = ev.old_ticker or (active.ticker if active is not None else None)
            if from_ticker is not None and from_ticker != ev.new_ticker:
                by_exchange[lst.exchange].append((ev, from_ticker))
                continue
        except SecurityMasterError:
            pass
        fallback.append(unit)

    refined: list[PlannedUnit] = []
    for exchange in sorted(by_exchange.keys()):
        refined.extend(resolve_venue_ticker_graph(effective_date, by_exchange[exchange]))
    refined.extend(fallback)
    return refined


class _ExecutionBackend(Protocol):
    """Transaction-scoping strategy parameterizing UoW-scoped vs pool-backed isolated loops."""

    async def execute_unit(
        self,
        unit: PlannedUnit,
        *,
        options: CorporateActionApplyOptions,
        run_id: UUID | None,
        raw_artifact_id: UUID | None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None,
    ) -> list[CorporateActionOutcome]: ...

    async def resolve_causal_keys(self, event: CorporateActionEventInput) -> set[str]: ...

    async def refine_unscoped_ticker_units(
        self, units: Sequence[PlannedUnit]
    ) -> list[PlannedUnit]: ...

    async def persist_failure(
        self,
        event: CorporateActionEventInput,
        *,
        run_id: UUID,
        raw_artifact_id: UUID | None,
        error_code: str,
        error_detail: str,
        metrics: CorporateActionRunMetrics,
    ) -> None: ...


class _UowExecutionBackend:
    """Executes isolated units via savepoints inside a caller-managed SecurityMasterUnitOfWork."""

    def __init__(
        self,
        uow: SecurityMasterUnitOfWork,
        executor: CorporateActionLedgerExecutor,
    ) -> None:
        self._uow = uow
        self._executor = executor

    async def execute_unit(
        self,
        unit: PlannedUnit,
        *,
        options: CorporateActionApplyOptions,
        run_id: UUID | None,
        raw_artifact_id: UUID | None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None,
    ) -> list[CorporateActionOutcome]:
        async with self._uow.savepoint():
            return await self._executor.execute_unit_in_uow(
                self._uow,
                unit,
                options=options,
                raw_artifact_id=raw_artifact_id,
                artifact_id_by_event_key=artifact_id_by_event_key,
                run_id=run_id,
            )

    async def resolve_causal_keys(self, event: CorporateActionEventInput) -> set[str]:
        return await resolve_entity_causal_keys(self._uow, event)

    async def refine_unscoped_ticker_units(
        self, units: Sequence[PlannedUnit]
    ) -> list[PlannedUnit]:
        return await _refine_unscoped_ticker_units_in_uow(self._uow, units)

    async def persist_failure(
        self,
        event: CorporateActionEventInput,
        *,
        run_id: UUID,
        raw_artifact_id: UUID | None,
        error_code: str,
        error_detail: str,
        metrics: CorporateActionRunMetrics,
    ) -> None:
        await self._executor.record_isolated_failure_in_uow(
            self._uow,
            event,
            run_id=run_id,
            raw_artifact_id=raw_artifact_id,
            error_code=error_code,
            error_detail=error_detail,
            metrics=metrics,
        )


class _PoolExecutionBackend:
    """Executes each isolated unit in its own independent SecurityMasterUnitOfWork transaction."""

    def __init__(
        self,
        postgres: PostgresClient,
        executor: CorporateActionLedgerExecutor,
    ) -> None:
        self._postgres = postgres
        self._executor = executor

    async def execute_unit(
        self,
        unit: PlannedUnit,
        *,
        options: CorporateActionApplyOptions,
        run_id: UUID | None,
        raw_artifact_id: UUID | None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None,
    ) -> list[CorporateActionOutcome]:
        async with SecurityMasterUnitOfWork(self._postgres) as uow:
            return await self._executor.execute_unit_in_uow(
                uow,
                unit,
                options=options,
                raw_artifact_id=raw_artifact_id,
                artifact_id_by_event_key=artifact_id_by_event_key,
                run_id=run_id,
            )

    async def resolve_causal_keys(self, event: CorporateActionEventInput) -> set[str]:
        async with SecurityMasterUnitOfWork(self._postgres, read_only=True) as uow:
            return await resolve_entity_causal_keys(uow, event)

    async def refine_unscoped_ticker_units(
        self, units: Sequence[PlannedUnit]
    ) -> list[PlannedUnit]:
        async with SecurityMasterUnitOfWork(self._postgres, read_only=True) as uow:
            return await _refine_unscoped_ticker_units_in_uow(uow, units)

    async def persist_failure(
        self,
        event: CorporateActionEventInput,
        *,
        run_id: UUID,
        raw_artifact_id: UUID | None,
        error_code: str,
        error_detail: str,
        metrics: CorporateActionRunMetrics,
    ) -> None:
        async with SecurityMasterUnitOfWork(self._postgres) as uow:
            await self._executor.record_isolated_failure_in_uow(
                uow,
                event,
                run_id=run_id,
                raw_artifact_id=raw_artifact_id,
                error_code=error_code,
                error_detail=error_detail,
                metrics=metrics,
            )


class CorporateActionBatchRunner:
    """Plans and executes corporate action batches with causal barriers and fault isolation."""

    PIPELINE_NAME = "corporate_actions_lifecycle"

    def __init__(
        self,
        *,
        executor: CorporateActionLedgerExecutor | None = None,
        planner: CorporateActionPlanner | None = None,
    ) -> None:
        self._executor = executor or CorporateActionLedgerExecutor()
        self._planner = planner or CorporateActionPlanner()

    async def replay_in_uow(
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
        """Plan and execute events inside a caller-managed UoW (ideal for REST API & tests)."""
        opts = options or CorporateActionApplyOptions()
        plan = self._planner.plan(events)
        metrics = CorporateActionRunMetrics()
        effective_as_of = as_of_date or (
            max((ev.effective_date for ev in events), default=date.today())
        )
        run_repo = RunAuditRepository(uow.connection)

        if opts.dry_run:
            outcomes = await self._run_dry_run_in_uow(uow, plan, opts=opts, metrics=metrics)
            return CorporateActionReplaySummary(
                run_id=None,
                status=_compute_run_status(metrics),
                dry_run=True,
                atomic_batch=atomic_batch,
                metrics=metrics.to_dict(),
                outcomes=tuple(outcomes),
            )

        async with translate_pg_errors():
            run = await run_repo.create_run(
                pipeline_name=self.PIPELINE_NAME,
                mode=mode,
                scope=scope,
                as_of_date=effective_as_of,
                config_json={
                    "atomic_batch": atomic_batch,
                    "allow_historical_splice": opts.allow_historical_splice,
                    "event_count": len(events),
                    "planned_units": len(plan),
                    "raw_artifact_id": str(raw_artifact_id) if raw_artifact_id else None,
                },
            )
        run_id = run.run_id

        if atomic_batch:
            outcomes = await self._run_atomic_in_uow(
                uow,
                plan,
                opts=opts,
                run_id=run_id,
                raw_artifact_id=raw_artifact_id,
                artifact_id_by_event_key=artifact_id_by_event_key,
                metrics=metrics,
            )
        else:
            outcomes = await self._run_isolated_loop(
                plan,
                backend=_UowExecutionBackend(uow, self._executor),
                opts=opts,
                run_id=run_id,
                raw_artifact_id=raw_artifact_id,
                artifact_id_by_event_key=artifact_id_by_event_key,
                metrics=metrics,
                dry_run=False,
            )

        final_status = _compute_run_status(metrics)
        async with translate_pg_errors():
            await run_repo.finish_run(
                run_id,
                status=final_status,
                metrics=metrics.to_dict(),
            )
        return CorporateActionReplaySummary(
            run_id=run_id,
            status=final_status,
            dry_run=False,
            atomic_batch=atomic_batch,
            metrics=metrics.to_dict(),
            outcomes=tuple(outcomes),
        )

    async def replay_with_pool(
        self,
        postgres: PostgresClient,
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
        """Plan and execute events over a PostgresClient with per-unit or atomic transactions."""
        opts = options or CorporateActionApplyOptions()
        plan = self._planner.plan(events)
        metrics = CorporateActionRunMetrics()
        effective_as_of = as_of_date or (
            max((ev.effective_date for ev in events), default=date.today())
        )

        if opts.dry_run:
            async with SecurityMasterUnitOfWork(postgres) as uow:
                outcomes = await self._run_dry_run_in_uow(uow, plan, opts=opts, metrics=metrics)
            for pq in pre_quarantine:
                metrics.record_quarantine(pq.severity)
            return CorporateActionReplaySummary(
                run_id=None,
                status=_compute_run_status(metrics, has_pre_quarantine=bool(pre_quarantine)),
                dry_run=True,
                atomic_batch=atomic_batch,
                metrics=metrics.to_dict(),
                outcomes=tuple(outcomes),
            )

        if run_id is None:
            async with SecurityMasterUnitOfWork(postgres) as uow, translate_pg_errors():
                run = await RunAuditRepository(uow.connection).create_run(
                    pipeline_name=self.PIPELINE_NAME,
                    mode=mode,
                    scope=scope,
                    as_of_date=effective_as_of,
                    config_json={
                        "atomic_batch": atomic_batch,
                        "allow_historical_splice": opts.allow_historical_splice,
                        "event_count": len(events),
                        "planned_units": len(plan),
                        "raw_artifact_id": str(raw_artifact_id) if raw_artifact_id else None,
                    },
                )
                run_id = run.run_id

        if pre_quarantine:
            await self._flush_quarantine_entries(postgres, run_id, pre_quarantine, metrics)

        try:
            if atomic_batch:
                async with SecurityMasterUnitOfWork(postgres) as uow:
                    outcomes = await self._run_atomic_in_uow(
                        uow,
                        plan,
                        opts=opts,
                        run_id=run_id,
                        raw_artifact_id=raw_artifact_id,
                        artifact_id_by_event_key=artifact_id_by_event_key,
                        metrics=metrics,
                    )
            else:
                outcomes = await self._run_isolated_loop(
                    plan,
                    backend=_PoolExecutionBackend(postgres, self._executor),
                    opts=opts,
                    run_id=run_id,
                    raw_artifact_id=raw_artifact_id,
                    artifact_id_by_event_key=artifact_id_by_event_key,
                    metrics=metrics,
                    dry_run=False,
                )
        except Exception as exc:
            logger.exception("Corporate action replay run %s aborted", run_id)
            err_code = classify_error_code(exc)
            await self._flush_quarantine_entries(
                postgres,
                run_id,
                [
                    QuarantineEvent(
                        source="corporate_actions",
                        entity_key=str(run_id),
                        stage=QuarantineStage.PERSIST,
                        severity=QuarantineSeverity.ERROR,
                        failure_code=err_code,
                        detail=f"Atomic corporate action replay rolled back: {exc}",
                        payload_json={
                            "run_id": str(run_id),
                            "error_type": type(exc).__name__,
                        },
                    )
                ],
                metrics,
            )
            async with SecurityMasterUnitOfWork(postgres) as uow, translate_pg_errors():
                await RunAuditRepository(uow.connection).finish_run(
                    run_id,
                    status=RunStatus.FAILED,
                    metrics=metrics.to_dict(),
                    error_summary=str(exc),
                )
            if atomic_batch and isinstance(exc, SecurityMasterError):
                raise
            return CorporateActionReplaySummary(
                run_id=run_id,
                status=RunStatus.FAILED,
                dry_run=False,
                atomic_batch=atomic_batch,
                metrics=metrics.to_dict(),
                outcomes=(),
            )

        final_status = _compute_run_status(metrics)
        async with SecurityMasterUnitOfWork(postgres) as uow, translate_pg_errors():
            await RunAuditRepository(uow.connection).finish_run(
                run_id,
                status=final_status,
                metrics=metrics.to_dict(),
            )
        return CorporateActionReplaySummary(
            run_id=run_id,
            status=final_status,
            dry_run=False,
            atomic_batch=atomic_batch,
            metrics=metrics.to_dict(),
            outcomes=tuple(outcomes),
        )

    # ------------------------------------------------------------------
    # Internal batch execution loops
    # ------------------------------------------------------------------

    async def _run_dry_run_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        plan: Sequence[PlannedUnit],
        *,
        opts: CorporateActionApplyOptions,
        metrics: CorporateActionRunMetrics,
    ) -> list[CorporateActionOutcome]:
        outcomes: list[CorporateActionOutcome] = []
        try:
            async with uow.savepoint():
                outcomes = await self._run_isolated_loop(
                    plan,
                    backend=_UowExecutionBackend(uow, self._executor),
                    opts=opts,
                    run_id=None,
                    raw_artifact_id=None,
                    artifact_id_by_event_key=None,
                    metrics=metrics,
                    dry_run=True,
                )
                raise DryRunRollback()
        except DryRunRollback:
            pass
        return outcomes

    async def _run_atomic_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        plan: Sequence[PlannedUnit],
        *,
        opts: CorporateActionApplyOptions,
        run_id: UUID,
        raw_artifact_id: UUID | None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None,
        metrics: CorporateActionRunMetrics,
    ) -> list[CorporateActionOutcome]:
        await lock_corporate_action_replay(uow.connection)
        backend = _UowExecutionBackend(uow, self._executor)
        outcomes: list[CorporateActionOutcome] = []
        idx = 0
        while idx < len(plan):
            batch_units, idx = await self._consume_next_units(plan, idx, backend=backend)
            for unit in batch_units:
                unit_outcomes = await self._executor.execute_unit_in_uow(
                    uow,
                    unit,
                    options=opts,
                    raw_artifact_id=raw_artifact_id,
                    artifact_id_by_event_key=artifact_id_by_event_key,
                    run_id=run_id,
                )
                _accumulate_unit_outcomes(unit, unit_outcomes, metrics)
                outcomes.extend(unit_outcomes)
        return outcomes

    async def _run_isolated_loop(
        self,
        plan: Sequence[PlannedUnit],
        *,
        backend: _ExecutionBackend,
        opts: CorporateActionApplyOptions,
        run_id: UUID | None,
        raw_artifact_id: UUID | None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None,
        metrics: CorporateActionRunMetrics,
        dry_run: bool,
    ) -> list[CorporateActionOutcome]:
        outcomes: list[CorporateActionOutcome] = []
        failed_keys: set[str] = set()
        has_failed_entity_ids = False
        idx = 0

        while idx < len(plan):
            batch_units, idx = await self._consume_next_units(plan, idx, backend=backend)
            for unit in batch_units:
                unit_keys = set().union(*(causal_keys_for_event(e) for e in unit.events))
                if has_failed_entity_ids and not (unit_keys & failed_keys):
                    for ev in unit.events:
                        unit_keys.update(await backend.resolve_causal_keys(ev))

                if unit_keys & failed_keys:
                    for ev in unit.events:
                        metrics.events_seen += 1
                        metrics.events_causal_blocked += 1
                        blocked = _causal_blocked_outcome(ev, dry_run=dry_run)
                        if not dry_run and run_id is not None:
                            await backend.persist_failure(
                                ev,
                                run_id=run_id,
                                raw_artifact_id=artifact_id_for_event(
                                    ev, raw_artifact_id, artifact_id_by_event_key
                                ),
                                error_code="UPSTREAM_CAUSAL_FAILURE",
                                error_detail=blocked.error_detail
                                or "Blocked by prior event failure",
                                metrics=metrics,
                            )
                        outcomes.append(blocked)
                    continue

                try:
                    unit_outcomes = await backend.execute_unit(
                        unit,
                        options=opts,
                        run_id=run_id,
                        raw_artifact_id=raw_artifact_id,
                        artifact_id_by_event_key=artifact_id_by_event_key,
                    )
                    _accumulate_unit_outcomes(unit, unit_outcomes, metrics)
                    outcomes.extend(unit_outcomes)
                except Exception as exc:  # noqa: BLE001
                    if not dry_run:
                        logger.warning(
                            "Quarantining corporate action unit (%s on %s): %s",
                            unit.kind,
                            unit.effective_date,
                            exc,
                        )
                    failed_keys.update(unit_keys)
                    for ev in unit.events:
                        resolved_ids = await backend.resolve_causal_keys(ev)
                        if resolved_ids:
                            failed_keys.update(resolved_ids)
                            has_failed_entity_ids = True

                    code = classify_error_code(exc)
                    for ev in unit.events:
                        metrics.events_seen += 1
                        metrics.events_quarantined += 1
                        if not dry_run and run_id is not None:
                            await backend.persist_failure(
                                ev,
                                run_id=run_id,
                                raw_artifact_id=artifact_id_for_event(
                                    ev, raw_artifact_id, artifact_id_by_event_key
                                ),
                                error_code=code,
                                error_detail=str(exc),
                                metrics=metrics,
                            )
                        outcomes.append(
                            _quarantined_outcome(
                                ev, code=code, detail=str(exc), dry_run=dry_run
                            )
                        )
        return outcomes

    async def _consume_next_units(
        self,
        plan: Sequence[PlannedUnit],
        start_idx: int,
        *,
        backend: _ExecutionBackend,
    ) -> tuple[list[PlannedUnit], int]:
        """Group consecutive unscoped same-day Phase 40 ticker changes for dynamic swap detection."""
        first = plan[start_idx]
        if (
            first.kind == "single"
            and first.phase_priority == 40
            and isinstance(first.events[0], TickerChangeEvent)
            and first.events[0].listing.exchange is None
        ):
            end = start_idx + 1
            while end < len(plan):
                nxt = plan[end]
                if (
                    nxt.kind == "single"
                    and nxt.phase_priority == 40
                    and nxt.effective_date == first.effective_date
                    and isinstance(nxt.events[0], TickerChangeEvent)
                    and nxt.events[0].listing.exchange is None
                ):
                    end += 1
                else:
                    break
            if end - start_idx > 1:
                refined = await backend.refine_unscoped_ticker_units(plan[start_idx:end])
                return refined, end
        return [first], start_idx + 1

    async def _flush_quarantine_entries(
        self,
        postgres: PostgresClient,
        run_id: UUID,
        entries: Sequence[QuarantineEvent],
        metrics: CorporateActionRunMetrics,
    ) -> None:
        if not entries:
            return
        for entry in entries:
            metrics.record_quarantine(entry.severity)
        async with SecurityMasterUnitOfWork(postgres) as uow, translate_pg_errors():
            await RunAuditRepository(uow.connection).insert_quarantine_records(run_id, entries)
