"""Unified transactional replay runner for corporate actions (UoW-scoped and pool-backed)."""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from uuid import UUID

from sw.core.database.postgres import PostgresClient
from sw.core.ingestion.enums import (
    IngestionMode,
    IngestionScope,
    QuarantineSeverity,
    QuarantineStage,
    RunStatus,
)
from sw.core.ingestion.models import QuarantineEvent
from sw.core.ingestion.persistence.run_repo import IngestionRunRepository
from sw.security_master.domain.enums import CorporateActionStatus
from sw.security_master.domain.exceptions import (
    DuplicateEntityError,
    SecurityMasterError,
    translate_pg_errors,
)
from sw.security_master.domain.models.base import DomainModel
from sw.security_master.domain.models.corporate_action import (
    CorporateActionApplyOptions,
    CorporateActionEventInput,
    CorporateActionOutcome,
    TickerChangeEvent,
)
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services.corporate_actions.causal import (
    causal_keys_for_event,
    classify_error_code,
    resolve_entity_causal_keys,
)
from sw.security_master.services.corporate_actions.ledger_repo import (
    CorporateActionLedgerRecord,
    CorporateActionLedgerRepository,
)
from sw.security_master.services.corporate_actions.planner import (
    CorporateActionPlanner,
    PlannedUnit,
    resolve_venue_ticker_graph,
)
from sw.security_master.services.corporate_actions.resolvers import resolve_listing
from sw.security_master.services.corporate_actions.service import CorporateActionService

logger = logging.getLogger(__name__)


class _DryRunRollback(Exception):
    """Internal sentinel used to roll back a dry-run transaction cleanly after computing outcomes."""


@dataclass
class CorporateActionRunMetrics:
    """Mutable counters aggregated across a corporate action replay/apply run."""

    events_seen: int = 0
    events_applied: int = 0
    events_skipped_noop: int = 0
    events_quarantined: int = 0
    events_failed: int = 0
    events_causal_blocked: int = 0
    lineage_edges_created: int = 0
    swap_groups_applied: int = 0
    quarantine_errors: int = 0
    quarantine_warnings: int = 0
    quarantine_infos: int = 0

    def record_quarantine(self, severity: QuarantineSeverity | str) -> None:
        sev = str(severity)
        if sev == "error":
            self.quarantine_errors += 1
        elif sev == "warning":
            self.quarantine_warnings += 1
        else:
            self.quarantine_infos += 1

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


class CorporateActionReplaySummary(DomainModel):
    """Structured summary returned by replay_events / apply_file / REST replay."""

    run_id: UUID | None = None
    status: RunStatus
    dry_run: bool
    atomic_batch: bool
    metrics: dict[str, int]
    outcomes: tuple[CorporateActionOutcome, ...]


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


class CorporateActionReplayRunner:
    """Executes single and batched corporate actions with ledger idempotency and causal barriers."""

    PIPELINE_NAME = "corporate_actions_lifecycle"

    def __init__(
        self,
        *,
        service: CorporateActionService | None = None,
        planner: CorporateActionPlanner | None = None,
    ) -> None:
        self._service = service or CorporateActionService()
        self._planner = planner or CorporateActionPlanner()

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
                    outcome = await self._execute_single_in_uow(
                        uow,
                        event,
                        options=opts,
                        raw_artifact_id=raw_artifact_id,
                        run_id=run_id,
                    )
                    raise _DryRunRollback()
            except _DryRunRollback:
                pass
        else:
            outcome = await self._execute_single_in_uow(
                uow,
                event,
                options=opts,
                raw_artifact_id=raw_artifact_id,
                run_id=run_id,
            )
        assert outcome is not None
        return outcome

    async def replay_events_in_uow(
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
        ledger = CorporateActionLedgerRepository(uow.connection)
        run_repo = IngestionRunRepository(uow.connection)

        if opts.dry_run:
            outcomes = await self._run_dry_run_in_uow(
                uow,
                plan,
                opts=opts,
                metrics=metrics,
            )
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
            outcomes = await self._run_isolated_with_executor(
                plan,
                opts=opts,
                metrics=metrics,
                execute_unit=lambda unit: self._execute_unit_in_savepoint(
                    uow,
                    unit,
                    options=opts,
                    run_id=run_id,
                    raw_artifact_id=raw_artifact_id,
                    artifact_id_by_event_key=artifact_id_by_event_key,
                ),
                resolve_keys_for_event=lambda ev: resolve_entity_causal_keys(uow, ev),
                resolve_dynamic_units=lambda units: self._refine_unscoped_ticker_units(
                    uow, units
                ),
                persist_failure=lambda ev, code, detail: self._record_isolated_failure_in_uow(
                    ledger,
                    run_repo,
                    ev,
                    run_id=run_id,
                    raw_artifact_id=self._artifact_id_for_event(
                        ev, raw_artifact_id, artifact_id_by_event_key
                    ),
                    error_code=code,
                    error_detail=detail,
                    metrics=metrics,
                ),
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

    async def replay_events_with_pool(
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
                outcomes = await self._run_dry_run_in_uow(
                    uow,
                    plan,
                    opts=opts,
                    metrics=metrics,
                )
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
            async with postgres.connection() as conn, conn.transaction(), translate_pg_errors():
                run = await IngestionRunRepository(conn).create_run(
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
                outcomes = await self._run_isolated_with_executor(
                    plan,
                    opts=opts,
                    metrics=metrics,
                    execute_unit=lambda unit: self._execute_unit_in_fresh_uow(
                        postgres,
                        unit,
                        options=opts,
                        run_id=run_id,
                        raw_artifact_id=raw_artifact_id,
                        artifact_id_by_event_key=artifact_id_by_event_key,
                    ),
                    resolve_keys_for_event=lambda ev: self._resolve_causal_keys_in_pool(
                        postgres, ev
                    ),
                    resolve_dynamic_units=lambda units: self._refine_unscoped_ticker_units_in_pool(
                        postgres, units
                    ),
                    persist_failure=lambda ev, code, detail: self._persist_failed_in_pool(
                        postgres,
                        ev,
                        run_id=run_id,
                        raw_artifact_id=self._artifact_id_for_event(
                            ev, raw_artifact_id, artifact_id_by_event_key
                        ),
                        error_code=code,
                        error_detail=detail,
                        metrics=metrics,
                    ),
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
            async with postgres.connection() as conn, conn.transaction(), translate_pg_errors():
                await IngestionRunRepository(conn).finish_run(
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
        async with postgres.connection() as conn, conn.transaction(), translate_pg_errors():
            await IngestionRunRepository(conn).finish_run(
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
    # Unified Internal Execution Primitives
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
                outcomes = await self._run_isolated_with_executor(
                    plan,
                    opts=opts,
                    metrics=metrics,
                    execute_unit=lambda unit: self._execute_unit_in_savepoint(
                        uow,
                        unit,
                        options=opts,
                        run_id=None,
                        raw_artifact_id=None,
                        artifact_id_by_event_key=None,
                    ),
                    resolve_keys_for_event=lambda ev: resolve_entity_causal_keys(uow, ev),
                    resolve_dynamic_units=lambda units: self._refine_unscoped_ticker_units(
                        uow, units
                    ),
                    persist_failure=None,
                    dry_run=True,
                )
                raise _DryRunRollback()
        except _DryRunRollback:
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
        async with uow.connection.cursor() as cur:
            await cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                ("lifecycle:replay:global",),
            )
        outcomes: list[CorporateActionOutcome] = []
        idx = 0
        while idx < len(plan):
            batch_units, next_idx = await self._consume_next_units(
                plan,
                idx,
                resolve_dynamic_units=lambda units: self._refine_unscoped_ticker_units(
                    uow, units
                ),
            )
            idx = next_idx
            for unit in batch_units:
                unit_outcomes = await self._execute_unit_in_uow(
                    uow,
                    unit,
                    options=opts,
                    raw_artifact_id=raw_artifact_id,
                    artifact_id_by_event_key=artifact_id_by_event_key,
                    run_id=run_id,
                )
                self._accumulate_unit_outcomes(unit, unit_outcomes, metrics)
                outcomes.extend(unit_outcomes)
        return outcomes

    async def _run_isolated_with_executor(
        self,
        plan: Sequence[PlannedUnit],
        *,
        opts: CorporateActionApplyOptions,
        metrics: CorporateActionRunMetrics,
        execute_unit: Callable[[PlannedUnit], Awaitable[list[CorporateActionOutcome]]],
        resolve_keys_for_event: Callable[[CorporateActionEventInput], Awaitable[set[str]]],
        resolve_dynamic_units: Callable[
            [Sequence[PlannedUnit]], Awaitable[list[PlannedUnit]]
        ],
        persist_failure: Callable[
            [CorporateActionEventInput, str, str], Awaitable[None]
        ]
        | None,
        dry_run: bool,
    ) -> list[CorporateActionOutcome]:
        outcomes: list[CorporateActionOutcome] = []
        failed_keys: set[str] = set()
        has_failed_entity_ids = False
        idx = 0

        while idx < len(plan):
            batch_units, next_idx = await self._consume_next_units(
                plan,
                idx,
                resolve_dynamic_units=resolve_dynamic_units,
            )
            idx = next_idx

            for unit in batch_units:
                unit_keys = set().union(*(causal_keys_for_event(e) for e in unit.events))
                if has_failed_entity_ids and not (unit_keys & failed_keys):
                    for ev in unit.events:
                        unit_keys.update(await resolve_keys_for_event(ev))

                if unit_keys & failed_keys:
                    for ev in unit.events:
                        metrics.events_seen += 1
                        metrics.events_causal_blocked += 1
                        blocked = self._causal_blocked_outcome(ev, dry_run=dry_run)
                        if persist_failure is not None:
                            await persist_failure(
                                ev,
                                "UPSTREAM_CAUSAL_FAILURE",
                                blocked.error_detail or "Blocked by prior event failure",
                            )
                        outcomes.append(blocked)
                    continue

                try:
                    unit_outcomes = await execute_unit(unit)
                    self._accumulate_unit_outcomes(unit, unit_outcomes, metrics)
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
                        resolved_ids = await resolve_keys_for_event(ev)
                        if resolved_ids:
                            failed_keys.update(resolved_ids)
                            has_failed_entity_ids = True

                    code = classify_error_code(exc)
                    for ev in unit.events:
                        metrics.events_seen += 1
                        metrics.events_quarantined += 1
                        if persist_failure is not None:
                            await persist_failure(ev, code, str(exc))
                        outcomes.append(
                            self._quarantined_outcome(
                                ev, code=code, detail=str(exc), dry_run=dry_run
                            )
                        )
        return outcomes

    async def _consume_next_units(
        self,
        plan: Sequence[PlannedUnit],
        start_idx: int,
        *,
        resolve_dynamic_units: Callable[
            [Sequence[PlannedUnit]], Awaitable[list[PlannedUnit]]
        ],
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
                refined = await resolve_dynamic_units(plan[start_idx:end])
                return refined, end
        return [first], start_idx + 1

    async def _refine_unscoped_ticker_units(
        self,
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

    async def _refine_unscoped_ticker_units_in_pool(
        self,
        postgres: PostgresClient,
        units: Sequence[PlannedUnit],
    ) -> list[PlannedUnit]:
        async with SecurityMasterUnitOfWork(postgres, read_only=True) as uow:
            return await self._refine_unscoped_ticker_units(uow, units)

    async def _execute_unit_in_savepoint(
        self,
        uow: SecurityMasterUnitOfWork,
        unit: PlannedUnit,
        *,
        options: CorporateActionApplyOptions,
        run_id: UUID | None,
        raw_artifact_id: UUID | None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None,
    ) -> list[CorporateActionOutcome]:
        async with uow.savepoint():
            return await self._execute_unit_in_uow(
                uow,
                unit,
                options=options,
                raw_artifact_id=raw_artifact_id,
                artifact_id_by_event_key=artifact_id_by_event_key,
                run_id=run_id,
            )

    async def _execute_unit_in_fresh_uow(
        self,
        postgres: PostgresClient,
        unit: PlannedUnit,
        *,
        options: CorporateActionApplyOptions,
        run_id: UUID | None,
        raw_artifact_id: UUID | None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None,
    ) -> list[CorporateActionOutcome]:
        async with SecurityMasterUnitOfWork(postgres) as uow:
            return await self._execute_unit_in_uow(
                uow,
                unit,
                options=options,
                raw_artifact_id=raw_artifact_id,
                artifact_id_by_event_key=artifact_id_by_event_key,
                run_id=run_id,
            )

    async def _execute_unit_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        unit: PlannedUnit,
        *,
        options: CorporateActionApplyOptions,
        raw_artifact_id: UUID | None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None,
        run_id: UUID | None,
    ) -> list[CorporateActionOutcome]:
        if unit.kind == "single":
            ev = unit.events[0]
            outcome = await self._execute_single_in_uow(
                uow,
                ev,
                options=options,
                raw_artifact_id=self._artifact_id_for_event(
                    ev, raw_artifact_id, artifact_id_by_event_key
                ),
                run_id=run_id,
            )
            return [outcome]

        ledger = CorporateActionLedgerRepository(uow.connection)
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

        raw_outcomes = await self._service.apply_ticker_swap_group_in_uow(
            uow, swap_events, options=options
        )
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
                raw_artifact_id=self._artifact_id_for_event(
                    ev, raw_artifact_id, artifact_id_by_event_key
                ),
                run_id=run_id,
                mark_applied_at=(out.status == CorporateActionStatus.APPLIED),
                affected_entities=out.affected_entities,
            )
            persisted.append(out.model_copy(update={"event_id": rec.event_id}))
        return persisted

    async def _execute_single_in_uow(
        self,
        uow: SecurityMasterUnitOfWork,
        event: CorporateActionEventInput,
        *,
        options: CorporateActionApplyOptions,
        raw_artifact_id: UUID | None,
        run_id: UUID | None,
    ) -> CorporateActionOutcome:
        ledger = CorporateActionLedgerRepository(uow.connection)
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

        out = await self._service.apply_event_in_uow(uow, event, options=options)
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

    async def _record_isolated_failure_in_uow(
        self,
        ledger: CorporateActionLedgerRepository,
        run_repo: IngestionRunRepository,
        event: CorporateActionEventInput,
        *,
        run_id: UUID,
        raw_artifact_id: UUID | None,
        error_code: str,
        error_detail: str,
        metrics: CorporateActionRunMetrics,
    ) -> None:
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

    async def _persist_failed_in_pool(
        self,
        postgres: PostgresClient,
        event: CorporateActionEventInput,
        *,
        run_id: UUID,
        raw_artifact_id: UUID | None,
        error_code: str,
        error_detail: str,
        metrics: CorporateActionRunMetrics,
    ) -> None:
        async with postgres.connection() as conn, conn.transaction():
            await self._record_isolated_failure_in_uow(
                CorporateActionLedgerRepository(conn),
                IngestionRunRepository(conn),
                event,
                run_id=run_id,
                raw_artifact_id=raw_artifact_id,
                error_code=error_code,
                error_detail=error_detail,
                metrics=metrics,
            )

    async def _resolve_causal_keys_in_pool(
        self,
        postgres: PostgresClient,
        event: CorporateActionEventInput,
    ) -> set[str]:
        async with SecurityMasterUnitOfWork(postgres, read_only=True) as uow:
            return await resolve_entity_causal_keys(uow, event)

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
        async with postgres.connection() as conn, conn.transaction(), translate_pg_errors():
            await IngestionRunRepository(conn).insert_quarantine_records(run_id, entries)

    @staticmethod
    def _artifact_id_for_event(
        event: CorporateActionEventInput,
        default_artifact_id: UUID | None,
        artifact_id_by_event_key: Mapping[tuple[str, str], UUID] | None,
    ) -> UUID | None:
        if artifact_id_by_event_key is not None:
            matched = artifact_id_by_event_key.get(
                (event.source, event.resolved_external_event_id())
            )
            if matched is not None:
                return matched
        return default_artifact_id

    @staticmethod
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

    @staticmethod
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

    @staticmethod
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

