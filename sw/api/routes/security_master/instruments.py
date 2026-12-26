"""REST routes for financial instruments and instrument-level security identifiers."""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from sw.api.dependencies import ReadUoWDep, UoWDep
from sw.api.schemas.common import CloseIntervalRequest
from sw.api.schemas.security_master.common import CaseInsensitiveSecurityIdentifierType
from sw.api.schemas.security_master.instruments import (
    CloseActiveSecurityIdentifierRequest,
    InstrumentCreateRequest,
    InstrumentUpdateRequest,
    SecurityIdentifierCreateRequest,
    SecurityIdentifierTransitionRequest,
)
from sw.security_master.domain.exceptions import EntityNotFoundError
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
    uow: UoWDep,
) -> Instrument:
    if await uow.issuers.get_issuer(issuer_id) is None:
        raise EntityNotFoundError(f"Issuer {issuer_id} not found")
    return await uow.instruments.create_instrument(
        payload.to_domain(issuer_id),
        replace_primary=payload.replace_primary,
    )


@router.get("/issuers/{issuer_id}/instruments", response_model=list[Instrument])
async def list_instruments_by_issuer(issuer_id: UUID, uow: ReadUoWDep) -> list[Instrument]:
    if await uow.issuers.get_issuer(issuer_id) is None:
        raise EntityNotFoundError(f"Issuer {issuer_id} not found")
    return await uow.instruments.list_by_issuer(issuer_id)


@router.get("/instruments/{instrument_id}", response_model=Instrument)
async def get_instrument(instrument_id: UUID, uow: ReadUoWDep) -> Instrument:
    instrument = await uow.instruments.get_instrument(instrument_id)
    if instrument is None:
        raise EntityNotFoundError(f"Instrument {instrument_id} not found")
    return instrument


@router.patch("/instruments/{instrument_id}", response_model=Instrument)
async def update_instrument(
    instrument_id: UUID,
    payload: InstrumentUpdateRequest,
    uow: UoWDep,
) -> Instrument:
    return await uow.instruments.update_instrument(instrument_id, payload)


@router.post(
    "/issuers/{issuer_id}/instruments/{instrument_id}/set-primary",
    response_model=Instrument,
)
async def set_primary_instrument(
    issuer_id: UUID,
    instrument_id: UUID,
    uow: UoWDep,
) -> Instrument:
    return await uow.instruments.set_primary_instrument(issuer_id, instrument_id)


@router.get(
    "/instruments/{instrument_id}/identifiers",
    response_model=list[SecurityIdentifier],
)
async def list_security_identifiers(
    instrument_id: UUID,
    uow: ReadUoWDep,
    identifier_type: Annotated[CaseInsensitiveSecurityIdentifierType | None, Query()] = None,
    as_of: Annotated[
        date | None,
        Query(description="Filter to identifiers active on YYYY-MM-DD."),
    ] = None,
) -> list[SecurityIdentifier]:
    if await uow.instruments.get_instrument(instrument_id) is None:
        raise EntityNotFoundError(f"Instrument {instrument_id} not found")
    return await uow.security_identifiers.list_security_identifiers(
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
    uow: UoWDep,
) -> SecurityIdentifier:
    if await uow.instruments.get_instrument(instrument_id) is None:
        raise EntityNotFoundError(f"Instrument {instrument_id} not found")
    return await uow.security_identifiers.add_security_identifier(payload.to_domain(instrument_id))


@router.post(
    "/instruments/{instrument_id}/identifiers/transition",
    response_model=TemporalTransitionResult[SecurityIdentifier],
)
async def transition_security_identifier(
    instrument_id: UUID,
    payload: SecurityIdentifierTransitionRequest,
    uow: UoWDep,
) -> TemporalTransitionResult[SecurityIdentifier]:
    return await uow.security_identifiers.transition_security_identifier(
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
    uow: UoWDep,
) -> SecurityIdentifier:
    return await uow.security_identifiers.close_active_security_identifier(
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
    uow: UoWDep,
) -> SecurityIdentifier:
    return await uow.security_identifiers.close_security_identifier(identifier_id, payload.valid_to)
