"""REST routes for survivorship-bias-free point-in-time universe queries."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from sw.api.dependencies.common import AsOfDateDep
from sw.api.dependencies.security_master import UniverseFilterDep, UniverseSvcDep
from sw.api.schemas.security_master.universe import UniverseTimelineResponse
from sw.security_master.application.dto import (
    UniverseDiff,
    UniverseRangeMember,
    UniverseSnapshot,
)
from sw.security_master.domain.enums import UniverseGrain

router = APIRouter(prefix="/universe", tags=["universe"])


@router.get("", response_model=UniverseSnapshot)
async def get_active_universe(
    as_of: AsOfDateDep,
    filters: UniverseFilterDep,
    svc: UniverseSvcDep,
) -> UniverseSnapshot:
    return await svc.get_active_universe(as_of, filters=filters)


@router.get("/range", response_model=list[UniverseRangeMember])
async def get_universe_over_range(
    start_date: Annotated[date, Query(description="Inclusive start date (YYYY-MM-DD).")],
    end_date: Annotated[date, Query(description="Inclusive end date (YYYY-MM-DD).")],
    filters: UniverseFilterDep,
    svc: UniverseSvcDep,
) -> list[UniverseRangeMember]:
    return await svc.get_universe_over_range(start_date, end_date, filters=filters)


@router.get("/diff", response_model=UniverseDiff)
async def diff_universe(
    from_date: Annotated[date, Query(description="Baseline point-in-time date (YYYY-MM-DD).")],
    to_date: Annotated[date, Query(description="Comparison point-in-time date (YYYY-MM-DD).")],
    filters: UniverseFilterDep,
    svc: UniverseSvcDep,
) -> UniverseDiff:
    return await svc.diff_universe(from_date, to_date, filters=filters)


@router.get("/timeline", response_model=UniverseTimelineResponse)
async def get_universe_timeline(
    svc: UniverseSvcDep,
    start_date: Annotated[
        date | None,
        Query(
            description=(
                "Optional inclusive start date (YYYY-MM-DD). Defaults to Jan 1 of the "
                "earliest recorded listing year, or a 10-year fallback window when empty."
            ),
        ),
    ] = None,
    end_date: Annotated[
        date | None,
        Query(description="Optional inclusive end date (YYYY-MM-DD). Defaults to UTC today."),
    ] = None,
    buckets: Annotated[
        int,
        Query(ge=12, le=120, description="Number of evenly spaced sample points (12-120)."),
    ] = 48,
    grain: Annotated[
        UniverseGrain,
        Query(description="Count active exchange listings or distinct active instruments."),
    ] = UniverseGrain.LISTING,
) -> UniverseTimelineResponse:
    timeline = await svc.get_universe_timeline(
        start_date=start_date,
        end_date=end_date,
        buckets=buckets,
        grain=grain,
    )
    return UniverseTimelineResponse.model_validate(timeline)
