"""REST routes for Security Master issuers and temporal issuer history."""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response, status

from sw.api.dependencies.security_master import CurationSvcDep
from sw.api.schemas.common import CloseIntervalRequest
from sw.api.schemas.security_master.issuers import (
    IssuerCreateRequest,
    IssuerHistoryCreateRequest,
    IssuerHistoryTransitionRequest,
    IssuerSummaryPageResponse,
    IssuerUpdateRequest,
    IssuerWithHistoryCreateRequest,
    IssuerWithHistoryResponse,
)
from sw.security_master.domain.enums import IssuerStatus
from sw.security_master.domain.models.base import (
    NonEmptyStr,
    TemporalTransitionResult,
    UpperCodeStr,
)
from sw.security_master.domain.models.issuer import Issuer, IssuerCreate, IssuerHistory

router = APIRouter(prefix="/issuers", tags=["issuers"])


@router.get("", response_model=list[Issuer])
async def list_issuers(
    response: Response,
    svc: CurationSvcDep,
    status_filter: Annotated[
        IssuerStatus | None,
        Query(alias="status", description="Filter issuers by current status."),
    ] = None,
    country: Annotated[
        UpperCodeStr | None,
        Query(description="Filter by issuer_history ISO country code (active or as_of)."),
    ] = None,
    q: Annotated[
        NonEmptyStr | None,
        Query(description="Case-insensitive substring search against legal_name or CIK."),
    ] = None,
    as_of: Annotated[
        date | None,
        Query(description="Optional point-in-time date (YYYY-MM-DD) for history filters."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Issuer]:
    items, total = await svc.list_issuers_with_total(
        status=status_filter,
        country=country,
        search=q,
        as_of=as_of,
        limit=limit,
        offset=offset,
    )
    response.headers["X-Total-Count"] = str(total)
    return items


@router.get("/summaries", response_model=IssuerSummaryPageResponse)
async def list_issuer_summaries(
    response: Response,
    svc: CurationSvcDep,
    status_filter: Annotated[
        IssuerStatus | None,
        Query(alias="status", description="Filter issuers by current status."),
    ] = None,
    country: Annotated[
        UpperCodeStr | None,
        Query(description="Filter by issuer_history ISO country code (active or as_of)."),
    ] = None,
    q: Annotated[
        NonEmptyStr | None,
        Query(description="Case-insensitive substring search against legal_name or CIK."),
    ] = None,
    as_of: Annotated[
        date | None,
        Query(description="Optional point-in-time date (YYYY-MM-DD) for history display & filters."),
    ] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> IssuerSummaryPageResponse:
    page = await svc.list_issuer_summaries(
        status=status_filter,
        country=country,
        search=q,
        as_of=as_of,
        limit=limit,
        offset=offset,
    )
    response.headers["X-Total-Count"] = str(page.total)
    return IssuerSummaryPageResponse.model_validate(page)


@router.post("", response_model=Issuer, status_code=status.HTTP_201_CREATED)
async def create_issuer(
    svc: CurationSvcDep,
    payload: IssuerCreateRequest | None = None,
) -> Issuer:
    req = payload or IssuerCreateRequest()
    return await svc.create_issuer(req.to_domain())


@router.post(
    "/with-history",
    response_model=IssuerWithHistoryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_issuer_with_history(
    payload: IssuerWithHistoryCreateRequest,
    svc: CurationSvcDep,
) -> IssuerWithHistoryResponse:
    issuer, history = await svc.create_issuer_with_history(
        payload.history.to_history_input(),
        issuer=IssuerCreate(status=payload.status),
    )
    return IssuerWithHistoryResponse(issuer=issuer, history=history)


@router.get("/{issuer_id}", response_model=Issuer)
async def get_issuer(issuer_id: UUID, svc: CurationSvcDep) -> Issuer:
    return await svc.get_issuer(issuer_id)


@router.patch("/{issuer_id}", response_model=Issuer)
async def update_issuer(
    issuer_id: UUID,
    payload: IssuerUpdateRequest,
    svc: CurationSvcDep,
) -> Issuer:
    return await svc.update_issuer(issuer_id, payload.to_domain())


@router.get("/{issuer_id}/history", response_model=list[IssuerHistory])
async def list_issuer_history(
    issuer_id: UUID,
    svc: CurationSvcDep,
    as_of: Annotated[date | None, Query(description="Filter to history active on YYYY-MM-DD.")] = None,
) -> list[IssuerHistory]:
    return await svc.list_issuer_history(issuer_id, as_of=as_of)


@router.get("/{issuer_id}/history/active", response_model=IssuerHistory)
async def get_active_issuer_history(issuer_id: UUID, svc: CurationSvcDep) -> IssuerHistory:
    return await svc.get_active_issuer_history(issuer_id)


@router.post(
    "/{issuer_id}/history",
    response_model=IssuerHistory,
    status_code=status.HTTP_201_CREATED,
)
async def add_issuer_history(
    issuer_id: UUID,
    payload: IssuerHistoryCreateRequest,
    svc: CurationSvcDep,
) -> IssuerHistory:
    return await svc.add_issuer_history(payload.to_domain(issuer_id))


@router.post(
    "/{issuer_id}/history/transition",
    response_model=TemporalTransitionResult[IssuerHistory],
)
async def transition_issuer_history(
    issuer_id: UUID,
    payload: IssuerHistoryTransitionRequest,
    svc: CurationSvcDep,
) -> TemporalTransitionResult[IssuerHistory]:
    return await svc.transition_issuer_history(
        issuer_id,
        payload.to_domain(),
        require_active=payload.require_active,
    )


@router.post("/{issuer_id}/history/close", response_model=IssuerHistory)
async def close_active_issuer_history(
    issuer_id: UUID,
    payload: CloseIntervalRequest,
    svc: CurationSvcDep,
) -> IssuerHistory:
    return await svc.close_active_issuer_history(issuer_id, payload.valid_to)
