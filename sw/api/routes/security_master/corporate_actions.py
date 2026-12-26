"""REST routes for Corporate Actions & Lifecycle Maintenance workflows."""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from sw.api.dependencies import CorporateActionRunnerDep, ReadUoWDep, UoWDep
from sw.api.schemas.security_master.corporate_actions import (
    CorporateActionApplyRequest,
    CorporateActionReplayRequest,
)
from sw.core.ingestion.enums import IngestionMode, IngestionScope
from sw.security_master.domain.enums import (
    AffectedEntityType,
    CorporateActionStatus,
    CorporateActionType,
)
from sw.security_master.domain.exceptions import EntityNotFoundError
from sw.security_master.domain.models.corporate_action import CorporateActionOutcome
from sw.security_master.services import (
    CorporateActionLedgerRecord,
    CorporateActionLedgerRepository,
    CorporateActionReplaySummary,
)

router = APIRouter(prefix="/corporate-actions", tags=["corporate-actions"])


@router.post("/apply", response_model=CorporateActionOutcome)
async def apply_corporate_action(
    payload: CorporateActionApplyRequest,
    uow: UoWDep,
    runner: CorporateActionRunnerDep,
) -> CorporateActionOutcome:
    """Apply a single corporate action atomically with ledger idempotency."""
    return await runner.apply_single_in_uow(
        uow,
        payload.event,
        options=payload.to_options(),
    )


@router.post("/replay", response_model=CorporateActionReplaySummary)
async def replay_corporate_actions(
    payload: CorporateActionReplayRequest,
    uow: UoWDep,
    runner: CorporateActionRunnerDep,
) -> CorporateActionReplaySummary:
    """Chronologically plan and execute a batch of corporate action events."""
    return await runner.replay_events_in_uow(
        uow,
        payload.events,
        mode=IngestionMode.REPLAY,
        scope=IngestionScope.FULL,
        as_of_date=payload.as_of_date,
        options=payload.to_options(),
        atomic_batch=payload.atomic_batch,
    )


@router.get("/events", response_model=list[CorporateActionLedgerRecord])
async def list_corporate_action_events(
    uow: ReadUoWDep,
    source: Annotated[str | None, Query()] = None,
    status: Annotated[CorporateActionStatus | None, Query()] = None,
    action_type: Annotated[CorporateActionType | None, Query()] = None,
    effective_from: Annotated[date | None, Query()] = None,
    effective_to: Annotated[date | None, Query()] = None,
    entity_type: Annotated[AffectedEntityType | None, Query()] = None,
    entity_id: Annotated[UUID | None, Query()] = None,
    run_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[CorporateActionLedgerRecord]:
    """List corporate action ledger events with optional entity, date, and status filters."""
    return await CorporateActionLedgerRepository(uow.connection).list_events(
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


@router.get("/events/{event_id}", response_model=CorporateActionLedgerRecord)
async def get_corporate_action_event(
    event_id: UUID,
    uow: ReadUoWDep,
) -> CorporateActionLedgerRecord:
    """Retrieve one corporate action ledger event and its affected entities."""
    record = await CorporateActionLedgerRepository(uow.connection).get_event(event_id)
    if record is None:
        raise EntityNotFoundError(f"CorporateActionEvent {event_id} not found")
    return record
