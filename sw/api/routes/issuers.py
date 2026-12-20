"""REST routes for Security Master issuers and temporal issuer history."""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from sw.api.dependencies import UoWDep
from sw.api.schemas.common import CloseIntervalRequest
from sw.api.schemas.issuers import (
    IssuerCreateRequest,
    IssuerHistoryCreateRequest,
    IssuerHistoryTransitionRequest,
    IssuerUpdateRequest,
    IssuerWithHistoryCreateRequest,
    IssuerWithHistoryResponse,
)
from sw.security_master.domain.exceptions import EntityNotFoundError
from sw.security_master.domain.models.base import TemporalTransitionResult
from sw.security_master.domain.models.issuer import (
    Issuer,
    IssuerCreate,
    IssuerHistory,
    IssuerHistoryCreate,
    IssuerHistoryTransition,
)

router = APIRouter(prefix="/issuers", tags=["issuers"])


@router.post("", response_model=Issuer, status_code=status.HTTP_201_CREATED)
async def create_issuer(
    uow: UoWDep,
    payload: IssuerCreateRequest | None = None,
) -> Issuer:
    req = payload or IssuerCreateRequest()
    return await uow.issuers.create_issuer(IssuerCreate(status=req.status))


@router.post(
    "/with-history",
    response_model=IssuerWithHistoryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_issuer_with_history(
    payload: IssuerWithHistoryCreateRequest,
    uow: UoWDep,
) -> IssuerWithHistoryResponse:
    issuer, history = await uow.issuers.create_issuer_with_history(
        payload.history.to_history_input(),
        issuer=IssuerCreate(status=payload.status),
    )
    return IssuerWithHistoryResponse(issuer=issuer, history=history)


@router.get("/{issuer_id}", response_model=Issuer)
async def get_issuer(issuer_id: UUID, uow: UoWDep) -> Issuer:
    issuer = await uow.issuers.get_issuer(issuer_id)
    if issuer is None:
        raise EntityNotFoundError(f"Issuer {issuer_id} not found")
    return issuer


@router.patch("/{issuer_id}", response_model=Issuer)
async def update_issuer(
    issuer_id: UUID,
    payload: IssuerUpdateRequest,
    uow: UoWDep,
) -> Issuer:
    return await uow.issuers.update_issuer(issuer_id, payload)


@router.get("/{issuer_id}/history", response_model=list[IssuerHistory])
async def list_issuer_history(
    issuer_id: UUID,
    uow: UoWDep,
    as_of: Annotated[date | None, Query(description="Filter to history active on YYYY-MM-DD.")] = None,
) -> list[IssuerHistory]:
    if await uow.issuers.get_issuer(issuer_id) is None:
        raise EntityNotFoundError(f"Issuer {issuer_id} not found")
    return await uow.issuers.list_issuer_history(issuer_id, as_of=as_of)


@router.get("/{issuer_id}/history/active", response_model=IssuerHistory)
async def get_active_issuer_history(issuer_id: UUID, uow: UoWDep) -> IssuerHistory:
    if await uow.issuers.get_issuer(issuer_id) is None:
        raise EntityNotFoundError(f"Issuer {issuer_id} not found")
    active = await uow.issuers.get_active_issuer_history(issuer_id)
    if active is None:
        raise EntityNotFoundError(f"No active issuer_history found for issuer {issuer_id}")
    return active


@router.post(
    "/{issuer_id}/history",
    response_model=IssuerHistory,
    status_code=status.HTTP_201_CREATED,
)
async def add_issuer_history(
    issuer_id: UUID,
    payload: IssuerHistoryCreateRequest,
    uow: UoWDep,
) -> IssuerHistory:
    return await uow.issuers.add_issuer_history(
        IssuerHistoryCreate(
            issuer_id=issuer_id,
            legal_name=payload.legal_name,
            cik=payload.cik,
            country=payload.country,
            valid_from=payload.valid_from,
            valid_to=payload.valid_to,
        )
    )


@router.post(
    "/{issuer_id}/history/transition",
    response_model=TemporalTransitionResult[IssuerHistory],
)
async def transition_issuer_history(
    issuer_id: UUID,
    payload: IssuerHistoryTransitionRequest,
    uow: UoWDep,
) -> TemporalTransitionResult[IssuerHistory]:
    transition = IssuerHistoryTransition(
        legal_name=payload.legal_name,
        cik=payload.cik,
        country=payload.country,
        effective_date=payload.effective_date,
        valid_to=payload.valid_to,
    )
    return await uow.issuers.transition_issuer_history(
        issuer_id,
        transition,
        require_active=payload.require_active,
    )


@router.post("/{issuer_id}/history/close", response_model=IssuerHistory)
async def close_active_issuer_history(
    issuer_id: UUID,
    payload: CloseIntervalRequest,
    uow: UoWDep,
) -> IssuerHistory:
    return await uow.issuers.close_active_issuer_history(issuer_id, payload.valid_to)
