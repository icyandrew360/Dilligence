"""REST routes for financial instruments and instrument-level security identifiers."""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from sw.api.dependencies.security_master import CurationSvcDep
from sw.api.schemas.common import CloseIntervalRequest
from sw.api.schemas.security_master.common import CaseInsensitiveSecurityIdentifierType
from sw.api.schemas.security_master.instruments import (
    CloseActiveSecurityIdentifierRequest,
    InstrumentCreateRequest,
    InstrumentUpdateRequest,
    SecurityIdentifierCreateRequest,
    SecurityIdentifierTransitionRequest,
)
from sw.security_master.domain.models.base import TemporalTransitionResult
from sw.security_master.domain.models.identifier import SecurityIdentifier
from sw.security_master.domain.models.instrument import Instrument

router = APIRouter(tags=["instruments"])


@router.post(
    "/issuers/{issuer_id}/instruments",
    response_model=Instrument,
    status_code=status.HTTP_201_CREATED,
)
async def create_instrument(
    issuer_id: UUID,
    payload: InstrumentCreateRequest,
    svc: CurationSvcDep,
) -> Instrument:
    return await svc.create_instrument(
        payload.to_domain(issuer_id),
        replace_primary=payload.replace_primary,
    )


@router.get("/issuers/{issuer_id}/instruments", response_model=list[Instrument])
async def list_instruments_by_issuer(issuer_id: UUID, svc: CurationSvcDep) -> list[Instrument]:
    return await svc.list_instruments_by_issuer(issuer_id)


@router.get("/instruments/{instrument_id}", response_model=Instrument)
async def get_instrument(instrument_id: UUID, svc: CurationSvcDep) -> Instrument:
    return await svc.get_instrument(instrument_id)


@router.patch("/instruments/{instrument_id}", response_model=Instrument)
async def update_instrument(
    instrument_id: UUID,
    payload: InstrumentUpdateRequest,
    svc: CurationSvcDep,
) -> Instrument:
    return await svc.update_instrument(instrument_id, payload.to_domain())


@router.post(
    "/issuers/{issuer_id}/instruments/{instrument_id}/set-primary",
    response_model=Instrument,
)
async def set_primary_instrument(
    issuer_id: UUID,
    instrument_id: UUID,
    svc: CurationSvcDep,
) -> Instrument:
    return await svc.set_primary_instrument(issuer_id, instrument_id)


@router.get(
    "/instruments/{instrument_id}/identifiers",
    response_model=list[SecurityIdentifier],
)
async def list_security_identifiers(
    instrument_id: UUID,
    svc: CurationSvcDep,
    identifier_type: Annotated[CaseInsensitiveSecurityIdentifierType | None, Query()] = None,
    as_of: Annotated[
        date | None,
        Query(description="Filter to identifiers active on YYYY-MM-DD."),
    ] = None,
) -> list[SecurityIdentifier]:
    return await svc.list_security_identifiers(
        instrument_id,
        identifier_type=identifier_type,
        as_of=as_of,
    )


@router.post(
    "/instruments/{instrument_id}/identifiers",
    response_model=SecurityIdentifier,
    status_code=status.HTTP_201_CREATED,
)
async def add_security_identifier(
    instrument_id: UUID,
    payload: SecurityIdentifierCreateRequest,
    svc: CurationSvcDep,
) -> SecurityIdentifier:
    return await svc.add_security_identifier(payload.to_domain(instrument_id))


@router.post(
    "/instruments/{instrument_id}/identifiers/transition",
    response_model=TemporalTransitionResult[SecurityIdentifier],
)
async def transition_security_identifier(
    instrument_id: UUID,
    payload: SecurityIdentifierTransitionRequest,
    svc: CurationSvcDep,
) -> TemporalTransitionResult[SecurityIdentifier]:
    return await svc.transition_security_identifier(
        instrument_id,
        payload.to_domain(),
        require_active=payload.require_active,
    )


@router.post(
    "/instruments/{instrument_id}/identifiers/close",
    response_model=SecurityIdentifier,
)
async def close_active_security_identifier(
    instrument_id: UUID,
    payload: CloseActiveSecurityIdentifierRequest,
    svc: CurationSvcDep,
) -> SecurityIdentifier:
    return await svc.close_active_security_identifier(
        instrument_id,
        payload.identifier_type,
        payload.valid_to,
        identifier_value=payload.identifier_value,
    )


@router.post(
    "/security-identifiers/{identifier_id}/close",
    response_model=SecurityIdentifier,
)
async def close_security_identifier(
    identifier_id: UUID,
    payload: CloseIntervalRequest,
    svc: CurationSvcDep,
) -> SecurityIdentifier:
    return await svc.close_security_identifier(identifier_id, payload.valid_to)
