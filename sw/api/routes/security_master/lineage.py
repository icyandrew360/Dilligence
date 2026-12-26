"""REST routes for corporate-action lineage edges and recursive graph/path lookups."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Query, status

from sw.api.dependencies import AsOfDateDep, LineageSvcDep, ReadUoWDep, UoWDep
from sw.api.schemas.security_master.lineage import (
    LineageEdgeCreateRequest,
    LineageEdgeUpdateRequest,
)
from sw.security_master.application.dto import (
    EffectiveInstrumentOutcome,
    LineageGraph,
    LineagePath,
)
from sw.security_master.domain.enums import LineageDirection, LineageEventType
from sw.security_master.domain.exceptions import EntityNotFoundError
from sw.security_master.domain.models.lineage import InstrumentLineage

router = APIRouter(tags=["lineage"])


@router.post("/lineage", response_model=InstrumentLineage, status_code=status.HTTP_201_CREATED)
async def create_lineage_edge(
    payload: LineageEdgeCreateRequest,
    uow: UoWDep,
) -> InstrumentLineage:
    return await uow.lineage.create_lineage_edge(payload)


@router.get("/lineage/{lineage_id}", response_model=InstrumentLineage)
async def get_lineage_edge(lineage_id: UUID, uow: ReadUoWDep) -> InstrumentLineage:
    edge = await uow.lineage.get_lineage_edge(lineage_id)
    if edge is None:
        raise EntityNotFoundError(f"InstrumentLineage {lineage_id} not found")
    return edge


@router.patch("/lineage/{lineage_id}", response_model=InstrumentLineage)
async def update_lineage_edge(
    lineage_id: UUID,
    payload: LineageEdgeUpdateRequest,
    uow: UoWDep,
) -> InstrumentLineage:
    return await uow.lineage.update_lineage_edge(lineage_id, payload)


@router.get(
    "/instruments/{instrument_id}/lineage/successors",
    response_model=list[InstrumentLineage],
)
async def list_lineage_successors(
    instrument_id: UUID,
    uow: ReadUoWDep,
    as_of: Annotated[
        date | None,
        Query(description="Include outgoing edges with effective_date <= as_of."),
    ] = None,
) -> list[InstrumentLineage]:
    if await uow.instruments.get_instrument(instrument_id) is None:
        raise EntityNotFoundError(f"Instrument {instrument_id} not found")
    return await uow.lineage.list_successors(instrument_id, as_of=as_of)


@router.get(
    "/instruments/{instrument_id}/lineage/predecessors",
    response_model=list[InstrumentLineage],
)
async def list_lineage_predecessors(
    instrument_id: UUID,
    uow: ReadUoWDep,
    as_of: Annotated[
        date | None,
        Query(description="Include incoming edges with effective_date <= as_of."),
    ] = None,
) -> list[InstrumentLineage]:
    if await uow.instruments.get_instrument(instrument_id) is None:
        raise EntityNotFoundError(f"Instrument {instrument_id} not found")
    return await uow.lineage.list_predecessors(instrument_id, as_of=as_of)


@router.get(
    "/instruments/{instrument_id}/lineage/graph",
    response_model=LineageGraph,
)
async def traverse_lineage_graph(
    instrument_id: UUID,
    svc: LineageSvcDep,
    direction: Annotated[LineageDirection, Query()] = LineageDirection.FORWARD,
    as_of: Annotated[
        date | None,
        Query(description="Upper effective_date bound (YYYY-MM-DD)."),
    ] = None,
    from_date: Annotated[
        date | None,
        Query(description="Lower effective_date bound (YYYY-MM-DD)."),
    ] = None,
    event_types: Annotated[list[LineageEventType] | None, Query()] = None,
    max_depth: Annotated[int, Query(ge=1, le=100)] = 20,
) -> LineageGraph:
    return await svc.traverse(
        instrument_id,
        direction=direction,
        as_of_date=as_of,
        from_date=from_date,
        event_types=event_types,
        max_depth=max_depth,
    )


@router.get(
    "/instruments/{instrument_id}/lineage/paths",
    response_model=list[LineagePath],
)
async def get_lineage_paths(
    instrument_id: UUID,
    svc: LineageSvcDep,
    direction: Annotated[
        Literal[LineageDirection.FORWARD, LineageDirection.BACKWARD],
        Query(),
    ] = LineageDirection.FORWARD,
    as_of: Annotated[
        date | None,
        Query(description="Upper effective_date bound (YYYY-MM-DD)."),
    ] = None,
    from_date: Annotated[
        date | None,
        Query(description="Lower effective_date bound (YYYY-MM-DD)."),
    ] = None,
    event_types: Annotated[list[LineageEventType] | None, Query()] = None,
    max_depth: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[LineagePath]:
    return await svc.get_lineage_paths(
        instrument_id,
        direction=direction,
        as_of_date=as_of,
        from_date=from_date,
        event_types=event_types,
        max_depth=max_depth,
    )


@router.get(
    "/instruments/{instrument_id}/lineage/effective",
    response_model=list[EffectiveInstrumentOutcome],
)
async def resolve_effective_instruments(
    instrument_id: UUID,
    as_of: AsOfDateDep,
    svc: LineageSvcDep,
    from_date: Annotated[
        date | None,
        Query(description="Optional starting holding date (YYYY-MM-DD)."),
    ] = None,
    include_spinoffs: Annotated[bool, Query()] = True,
    max_depth: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[EffectiveInstrumentOutcome]:
    return await svc.resolve_effective_instruments(
        instrument_id,
        as_of_date=as_of,
        from_date=from_date,
        include_spinoffs=include_spinoffs,
        max_depth=max_depth,
    )
