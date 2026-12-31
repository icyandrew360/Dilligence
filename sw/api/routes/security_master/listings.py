"""REST routes for exchange listings, temporal tickers, and listing identifiers."""

from __future__ import annotations

from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from sw.api.dependencies.security_master import CurationSvcDep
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
    svc: CurationSvcDep,
) -> Listing:
    return await svc.create_listing(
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
    svc: CurationSvcDep,
) -> ListingWithTickerResponse:
    listing, ticker = await svc.create_listing_with_ticker(
        payload.to_domain(instrument_id),
        payload.ticker,
        valid_from=payload.ticker_valid_from,
        valid_to=payload.ticker_valid_to,
        replace_primary=payload.replace_primary,
    )
    return ListingWithTickerResponse(listing=listing, ticker=ticker)


@router.get("/instruments/{instrument_id}/listings", response_model=list[Listing])
async def list_listings_by_instrument(instrument_id: UUID, svc: CurationSvcDep) -> list[Listing]:
    return await svc.list_listings_by_instrument(instrument_id)


@router.get("/listings/{listing_id}", response_model=Listing)
async def get_listing(listing_id: UUID, svc: CurationSvcDep) -> Listing:
    return await svc.get_listing(listing_id)


@router.patch("/listings/{listing_id}", response_model=Listing)
async def update_listing(
    listing_id: UUID,
    payload: ListingUpdateRequest,
    svc: CurationSvcDep,
) -> Listing:
    return await svc.update_listing(listing_id, payload.to_domain())


@router.post(
    "/instruments/{instrument_id}/listings/{listing_id}/set-primary",
    response_model=Listing,
)
async def set_primary_listing(
    instrument_id: UUID,
    listing_id: UUID,
    svc: CurationSvcDep,
) -> Listing:
    return await svc.set_primary_listing(instrument_id, listing_id)


@router.post("/listings/{listing_id}/delist", response_model=Listing)
async def delist_listing(
    listing_id: UUID,
    payload: ListingDelistRequest,
    svc: CurationSvcDep,
) -> Listing:
    return await svc.delist_listing(
        listing_id,
        payload.delisted_date,
        payload.reason,
        close_active_tickers=payload.close_active_tickers,
        close_active_identifiers=payload.close_active_identifiers,
    )


@router.get("/listings/{listing_id}/tickers", response_model=list[ListingTicker])
async def list_listing_tickers(
    listing_id: UUID,
    svc: CurationSvcDep,
    as_of: Annotated[
        date | None,
        Query(description="Filter to tickers active on YYYY-MM-DD."),
    ] = None,
) -> list[ListingTicker]:
    return await svc.list_listing_tickers(listing_id, as_of=as_of)


@router.get("/listings/{listing_id}/tickers/active", response_model=ListingTicker)
async def get_active_listing_ticker(listing_id: UUID, svc: CurationSvcDep) -> ListingTicker:
    return await svc.get_active_listing_ticker(listing_id)


@router.post(
    "/listings/{listing_id}/tickers",
    response_model=ListingTicker,
    status_code=status.HTTP_201_CREATED,
)
async def add_listing_ticker(
    listing_id: UUID,
    payload: ListingTickerCreateRequest,
    svc: CurationSvcDep,
) -> ListingTicker:
    return await svc.add_listing_ticker(payload.to_domain(listing_id))


@router.post(
    "/listings/{listing_id}/tickers/transition",
    response_model=TemporalTransitionResult[ListingTicker],
)
async def transition_listing_ticker(
    listing_id: UUID,
    payload: ListingTickerTransitionRequest,
    svc: CurationSvcDep,
) -> TemporalTransitionResult[ListingTicker]:
    return await svc.transition_listing_ticker(
        listing_id,
        payload.to_domain(),
        require_active=payload.require_active,
    )


@router.post("/listings/{listing_id}/tickers/close", response_model=ListingTicker)
async def close_active_listing_ticker(
    listing_id: UUID,
    payload: CloseIntervalRequest,
    svc: CurationSvcDep,
) -> ListingTicker:
    return await svc.close_active_listing_ticker(listing_id, payload.valid_to)


@router.get("/listings/{listing_id}/identifiers", response_model=list[ListingIdentifier])
async def list_listing_identifiers(
    listing_id: UUID,
    svc: CurationSvcDep,
    identifier_type: Annotated[CaseInsensitiveListingIdentifierType | None, Query()] = None,
    as_of: Annotated[
        date | None,
        Query(description="Filter to listing identifiers active on YYYY-MM-DD."),
    ] = None,
) -> list[ListingIdentifier]:
    return await svc.list_listing_identifiers(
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
    svc: CurationSvcDep,
) -> ListingIdentifier:
    return await svc.add_listing_identifier(payload.to_domain(listing_id))


@router.post(
    "/listings/{listing_id}/identifiers/transition",
    response_model=TemporalTransitionResult[ListingIdentifier],
)
async def transition_listing_identifier(
    listing_id: UUID,
    payload: ListingIdentifierTransitionRequest,
    svc: CurationSvcDep,
) -> TemporalTransitionResult[ListingIdentifier]:
    return await svc.transition_listing_identifier(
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
    svc: CurationSvcDep,
) -> ListingIdentifier:
    return await svc.close_active_listing_identifier(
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
    svc: CurationSvcDep,
) -> ListingIdentifier:
    return await svc.close_listing_identifier(
        listing_identifier_id,
        payload.valid_to,
    )
