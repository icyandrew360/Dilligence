"""REST routes for exchange listings, temporal tickers, and listing identifiers."""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from sw.api.dependencies import ReadUoWDep, UoWDep
from sw.api.schemas.common import CloseIntervalRequest
from sw.api.schemas.security_master.common import CaseInsensitiveListingIdentifierType
from sw.api.schemas.security_master.listings import (
    CloseActiveListingIdentifierRequest,
    ListingCreateRequest,
    ListingDelistRequest,
    ListingIdentifierCreateRequest,
    ListingIdentifierTransitionRequest,
    ListingTickerCreateRequest,
    ListingTickerTransitionRequest,
    ListingUpdateRequest,
    ListingWithTickerCreateRequest,
    ListingWithTickerResponse,
)
from sw.security_master.domain.exceptions import EntityNotFoundError
from sw.security_master.domain.models.base import TemporalTransitionResult
from sw.security_master.domain.models.identifier import ListingIdentifier
from sw.security_master.domain.models.listing import Listing, ListingTicker

router = APIRouter(tags=["listings"])


@router.post(
    "/instruments/{instrument_id}/listings",
    response_model=Listing,
    status_code=status.HTTP_201_CREATED,
)
async def create_listing(
    instrument_id: UUID,
    payload: ListingCreateRequest,
    uow: UoWDep,
) -> Listing:
    if await uow.instruments.get_instrument(instrument_id) is None:
        raise EntityNotFoundError(f"Instrument {instrument_id} not found")
    return await uow.listings.create_listing(
        payload.to_domain(instrument_id),
        replace_primary=payload.replace_primary,
    )


@router.post(
    "/instruments/{instrument_id}/listings/with-ticker",
    response_model=ListingWithTickerResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_listing_with_ticker(
    instrument_id: UUID,
    payload: ListingWithTickerCreateRequest,
    uow: UoWDep,
) -> ListingWithTickerResponse:
    if await uow.instruments.get_instrument(instrument_id) is None:
        raise EntityNotFoundError(f"Instrument {instrument_id} not found")
    listing, ticker = await uow.listings.create_listing_with_ticker(
        payload.to_domain(instrument_id),
        payload.ticker,
        valid_from=payload.ticker_valid_from,
        valid_to=payload.ticker_valid_to,
        replace_primary=payload.replace_primary,
    )
    return ListingWithTickerResponse(listing=listing, ticker=ticker)


@router.get("/instruments/{instrument_id}/listings", response_model=list[Listing])
async def list_listings_by_instrument(instrument_id: UUID, uow: ReadUoWDep) -> list[Listing]:
    if await uow.instruments.get_instrument(instrument_id) is None:
        raise EntityNotFoundError(f"Instrument {instrument_id} not found")
    return await uow.listings.list_by_instrument(instrument_id)


@router.get("/listings/{listing_id}", response_model=Listing)
async def get_listing(listing_id: UUID, uow: ReadUoWDep) -> Listing:
    listing = await uow.listings.get_listing(listing_id)
    if listing is None:
        raise EntityNotFoundError(f"Listing {listing_id} not found")
    return listing


@router.patch("/listings/{listing_id}", response_model=Listing)
async def update_listing(
    listing_id: UUID,
    payload: ListingUpdateRequest,
    uow: UoWDep,
) -> Listing:
    return await uow.listings.update_listing(listing_id, payload)


@router.post(
    "/instruments/{instrument_id}/listings/{listing_id}/set-primary",
    response_model=Listing,
)
async def set_primary_listing(
    instrument_id: UUID,
    listing_id: UUID,
    uow: UoWDep,
) -> Listing:
    return await uow.listings.set_primary_listing(instrument_id, listing_id)


@router.post("/listings/{listing_id}/delist", response_model=Listing)
async def delist_listing(
    listing_id: UUID,
    payload: ListingDelistRequest,
    uow: UoWDep,
) -> Listing:
    return await uow.listings.delist_listing(
        listing_id,
        payload.delisted_date,
        payload.reason,
        close_active_tickers=payload.close_active_tickers,
        close_active_identifiers=payload.close_active_identifiers,
    )


@router.get("/listings/{listing_id}/tickers", response_model=list[ListingTicker])
async def list_listing_tickers(
    listing_id: UUID,
    uow: ReadUoWDep,
    as_of: Annotated[
        date | None,
        Query(description="Filter to tickers active on YYYY-MM-DD."),
    ] = None,
) -> list[ListingTicker]:
    if await uow.listings.get_listing(listing_id) is None:
        raise EntityNotFoundError(f"Listing {listing_id} not found")
    return await uow.listings.list_tickers(listing_id, as_of=as_of)


@router.get("/listings/{listing_id}/tickers/active", response_model=ListingTicker)
async def get_active_listing_ticker(listing_id: UUID, uow: ReadUoWDep) -> ListingTicker:
    if await uow.listings.get_listing(listing_id) is None:
        raise EntityNotFoundError(f"Listing {listing_id} not found")
    active = await uow.listings.get_active_ticker(listing_id)
    if active is None:
        raise EntityNotFoundError(f"No active listing_ticker found for listing {listing_id}")
    return active


@router.post(
    "/listings/{listing_id}/tickers",
    response_model=ListingTicker,
    status_code=status.HTTP_201_CREATED,
)
async def add_listing_ticker(
    listing_id: UUID,
    payload: ListingTickerCreateRequest,
    uow: UoWDep,
) -> ListingTicker:
    return await uow.listings.add_listing_ticker(payload.to_domain(listing_id))


@router.post(
    "/listings/{listing_id}/tickers/transition",
    response_model=TemporalTransitionResult[ListingTicker],
)
async def transition_listing_ticker(
    listing_id: UUID,
    payload: ListingTickerTransitionRequest,
    uow: UoWDep,
) -> TemporalTransitionResult[ListingTicker]:
    return await uow.listings.transition_listing_ticker(
        listing_id,
        payload.to_domain(),
        require_active=payload.require_active,
    )


@router.post("/listings/{listing_id}/tickers/close", response_model=ListingTicker)
async def close_active_listing_ticker(
    listing_id: UUID,
    payload: CloseIntervalRequest,
    uow: UoWDep,
) -> ListingTicker:
    return await uow.listings.close_active_listing_ticker(listing_id, payload.valid_to)


@router.get("/listings/{listing_id}/identifiers", response_model=list[ListingIdentifier])
async def list_listing_identifiers(
    listing_id: UUID,
    uow: ReadUoWDep,
    identifier_type: Annotated[CaseInsensitiveListingIdentifierType | None, Query()] = None,
    as_of: Annotated[
        date | None,
        Query(description="Filter to listing identifiers active on YYYY-MM-DD."),
    ] = None,
) -> list[ListingIdentifier]:
    if await uow.listings.get_listing(listing_id) is None:
        raise EntityNotFoundError(f"Listing {listing_id} not found")
    return await uow.listing_identifiers.list_listing_identifiers(
        listing_id,
        identifier_type=identifier_type,
        as_of=as_of,
    )


@router.post(
    "/listings/{listing_id}/identifiers",
    response_model=ListingIdentifier,
    status_code=status.HTTP_201_CREATED,
)
async def add_listing_identifier(
    listing_id: UUID,
    payload: ListingIdentifierCreateRequest,
    uow: UoWDep,
) -> ListingIdentifier:
    if await uow.listings.get_listing(listing_id) is None:
        raise EntityNotFoundError(f"Listing {listing_id} not found")
    return await uow.listing_identifiers.add_listing_identifier(payload.to_domain(listing_id))


@router.post(
    "/listings/{listing_id}/identifiers/transition",
    response_model=TemporalTransitionResult[ListingIdentifier],
)
async def transition_listing_identifier(
    listing_id: UUID,
    payload: ListingIdentifierTransitionRequest,
    uow: UoWDep,
) -> TemporalTransitionResult[ListingIdentifier]:
    return await uow.listing_identifiers.transition_listing_identifier(
        listing_id,
        payload.to_domain(),
        require_active=payload.require_active,
    )


@router.post(
    "/listings/{listing_id}/identifiers/close",
    response_model=ListingIdentifier,
)
async def close_active_listing_identifier(
    listing_id: UUID,
    payload: CloseActiveListingIdentifierRequest,
    uow: UoWDep,
) -> ListingIdentifier:
    return await uow.listing_identifiers.close_active_listing_identifier(
        listing_id,
        payload.identifier_type,
        payload.valid_to,
    )


@router.post(
    "/listing-identifiers/{listing_identifier_id}/close",
    response_model=ListingIdentifier,
)
async def close_listing_identifier(
    listing_identifier_id: UUID,
    payload: CloseIntervalRequest,
    uow: UoWDep,
) -> ListingIdentifier:
    return await uow.listing_identifiers.close_listing_identifier(
        listing_identifier_id,
        payload.valid_to,
    )
