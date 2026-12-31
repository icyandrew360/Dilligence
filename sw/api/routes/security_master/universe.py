"""REST routes for survivorship-bias-free point-in-time universe queries."""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query

from sw.api.dependencies.common import AsOfDateDep
from sw.api.dependencies.security_master import UniverseFilterDep, UniverseSvcDep
from sw.security_master.application.dto import (
    UniverseDiff,
    UniverseRangeMember,
    UniverseSnapshot,
)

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
