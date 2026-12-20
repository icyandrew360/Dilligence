"""REST routes for financial instruments and instrument-level security identifiers."""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from sw.api.dependencies import UoWDep
from sw.api.schemas.common import CloseIntervalRequest
from sw.api.schemas.instruments import (
    CloseActiveSecurityIdentifierRequest,
    InstrumentCreateRequest,
    InstrumentUpdateRequest,
    SecurityIdentifierCreateRequest,
    SecurityIdentifierTransitionRequest,
)
from sw.security_master.domain.enums import SecurityIdentifierType
from sw.security_master.domain.exceptions import EntityNotFoundError
from sw.security_master.domain.models.base import TemporalTransitionResult
from sw.security_master.domain.models.identifier import (
    SecurityIdentifier,
    SecurityIdentifierCreate,
    SecurityIdentifierTransition,
)
from sw.security_master.domain.models.instrument import Instrument, InstrumentCreate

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
    return await uow.instruments.create_instrument(
        InstrumentCreate(
            issuer_id=issuer_id,
            security_type=payload.security_type,
            share_class=payload.share_class,
            share_class_figi=payload.share_class_figi,
            is_primary=payload.is_primary,
            status=payload.status,
        ),
        replace_primary=payload.replace_primary,
    )


@router.get("/issuers/{issuer_id}/instruments", response_model=list[Instrument])
async def list_instruments_by_issuer(issuer_id: UUID, uow: UoWDep) -> list[Instrument]:
    if await uow.issuers.get_issuer(issuer_id) is None:
        raise EntityNotFoundError(f"Issuer {issuer_id} not found")
    return await uow.instruments.list_by_issuer(issuer_id)


@router.get("/instruments/{instrument_id}", response_model=Instrument)
async def get_instrument(instrument_id: UUID, uow: UoWDep) -> Instrument:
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
    uow: UoWDep,
    identifier_type: Annotated[SecurityIdentifierType | None, Query()] = None,
    as_of: Annotated[
        date | None,
        Query(description="Filter to identifiers active on YYYY-MM-DD."),
    ] = None,
) -> list[SecurityIdentifier]:
    if await uow.instruments.get_instrument(instrument_id) is None:
        raise EntityNotFoundError(f"Instrument {instrument_id} not found")
    return await uow.identifiers.list_security_identifiers(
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
    return await uow.identifiers.add_security_identifier(
        SecurityIdentifierCreate(
            instrument_id=instrument_id,
            identifier_type=payload.identifier_type,
            identifier_value=payload.identifier_value,
            valid_from=payload.valid_from,
            valid_to=payload.valid_to,
        )
    )


@router.post(
    "/instruments/{instrument_id}/identifiers/transition",
    response_model=TemporalTransitionResult[SecurityIdentifier],
)
async def transition_security_identifier(
    instrument_id: UUID,
    payload: SecurityIdentifierTransitionRequest,
    uow: UoWDep,
) -> TemporalTransitionResult[SecurityIdentifier]:
    transition = SecurityIdentifierTransition(
        identifier_type=payload.identifier_type,
        identifier_value=payload.identifier_value,
        effective_date=payload.effective_date,
        valid_to=payload.valid_to,
        previous_identifier_id=payload.previous_identifier_id,
        previous_value=payload.previous_value,
    )
    return await uow.identifiers.transition_security_identifier(
        instrument_id,
        transition,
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
    return await uow.identifiers.close_active_security_identifier(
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
    return await uow.identifiers.close_security_identifier(identifier_id, payload.valid_to)
