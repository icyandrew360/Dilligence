"""REST routes for point-in-time single and batch identifier/ticker resolution."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query

from sw.api.dependencies import AsOfDateDep, ResolutionSvcDep
from sw.api.schemas.resolution import (
    BatchIdentifierResolveRequest,
    BatchIdentifierResolveResponse,
    BatchTickerResolveRequest,
    BatchTickerResolveResponse,
)
from sw.security_master.domain.enums import ResolutionIdentifierType
from sw.security_master.domain.exceptions import EntityNotFoundError
from sw.security_master.services.models import ResolvedIssuer, ResolvedSecurity

router = APIRouter(prefix="/resolve", tags=["resolution"])


@router.get("/ticker", response_model=ResolvedSecurity)
async def resolve_ticker(
    ticker: Annotated[str, Query(min_length=1, description="Exchange trading ticker symbol.")],
    as_of: AsOfDateDep,
    svc: ResolutionSvcDep,
    exchange: Annotated[
        str | None,
        Query(description="Optional exchange MIC to disambiguate cross-listed tickers."),
    ] = None,
) -> ResolvedSecurity:
    resolved = await svc.resolve_ticker(ticker, as_of, exchange=exchange)
    if resolved is None:
        raise EntityNotFoundError(f"Ticker '{ticker}' could not be resolved on {as_of}")
    return resolved


@router.get("/ticker/matches", response_model=list[ResolvedSecurity])
async def resolve_ticker_matches(
    ticker: Annotated[str, Query(min_length=1, description="Exchange trading ticker symbol.")],
    as_of: AsOfDateDep,
    svc: ResolutionSvcDep,
    exchange: Annotated[
        str | None,
        Query(description="Optional exchange MIC filter."),
    ] = None,
) -> list[ResolvedSecurity]:
    return await svc.resolve_ticker_matches(ticker, as_of, exchange=exchange)


@router.post("/tickers/batch", response_model=BatchTickerResolveResponse)
async def resolve_tickers_batch(
    payload: BatchTickerResolveRequest,
    svc: ResolutionSvcDep,
) -> BatchTickerResolveResponse:
    results = await svc.resolve_tickers_batch(payload.keys)
    return BatchTickerResolveResponse(results=results)


@router.get("/identifier", response_model=ResolvedSecurity)
async def resolve_identifier(
    identifier_type: Annotated[
        ResolutionIdentifierType,
        Query(description="Identifier scheme (ISIN, CUSIP, SEDOL, RIC, FIGI, etc.)."),
    ],
    identifier_value: Annotated[str, Query(min_length=1)],
    as_of: AsOfDateDep,
    svc: ResolutionSvcDep,
    exchange: Annotated[str | None, Query()] = None,
    resolve_canonical_listing: Annotated[bool, Query()] = False,
    preferred_exchanges: Annotated[list[str] | None, Query()] = None,
) -> ResolvedSecurity:
    resolved = await svc.resolve_identifier(
        identifier_type,
        identifier_value,
        as_of,
        exchange=exchange,
        resolve_canonical_listing=resolve_canonical_listing,
        preferred_exchanges=preferred_exchanges,
    )
    if resolved is None:
        raise EntityNotFoundError(
            f"Identifier {identifier_type}='{identifier_value}' could not be resolved on {as_of}"
        )
    return resolved


@router.post("/identifiers/batch", response_model=BatchIdentifierResolveResponse)
async def resolve_identifiers_batch(
    payload: BatchIdentifierResolveRequest,
    svc: ResolutionSvcDep,
) -> BatchIdentifierResolveResponse:
    results = await svc.resolve_identifiers_batch(
        payload.keys,
        resolve_canonical_listing=payload.resolve_canonical_listing,
        preferred_exchanges=payload.preferred_exchanges,
    )
    return BatchIdentifierResolveResponse(results=results)


@router.get("/issuer/cik/{cik}", response_model=ResolvedIssuer)
async def resolve_issuer_by_cik(
    cik: str,
    as_of: AsOfDateDep,
    svc: ResolutionSvcDep,
    include_instruments: Annotated[bool, Query()] = False,
) -> ResolvedIssuer:
    resolved = await svc.resolve_issuer_by_cik(
        cik,
        as_of,
        include_instruments=include_instruments,
    )
    if resolved is None:
        raise EntityNotFoundError(f"Issuer with CIK '{cik}' could not be resolved on {as_of}")
    return resolved
