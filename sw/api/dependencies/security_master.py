"""FastAPI dependency providers for Security Master application services and PIT query parsing."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import Depends, Query

from sw.api.dependencies.common import PostgresDep
from sw.security_master.application import (
    CorporateActionApplicationService,
    LineageService,
    ResolutionService,
    SecurityMasterCurationService,
    UniverseFilter,
    UniverseService,
)
from sw.security_master.domain.enums import SecurityType, UniverseGrain
from sw.security_master.domain.exceptions import InvalidQueryError
from sw.security_master.domain.models.base import UpperCodeStr

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def get_curation_service(postgres: PostgresDep) -> SecurityMasterCurationService:
    """Return a pool-backed SecurityMasterCurationService for entity CRUD & lifecycle mutations."""
    return SecurityMasterCurationService(postgres)


def get_resolution_service(postgres: PostgresDep) -> ResolutionService:
    """Return a pool-backed point-in-time ResolutionService."""
    return ResolutionService(postgres)


def get_lineage_service(postgres: PostgresDep) -> LineageService:
    """Return a pool-backed corporate-action LineageService."""
    return LineageService(postgres)


def get_universe_service(postgres: PostgresDep) -> UniverseService:
    """Return a pool-backed survivorship-bias-free UniverseService."""
    return UniverseService(postgres)


def get_corporate_action_service(
    postgres: PostgresDep,
) -> CorporateActionApplicationService:
    """Return a pool-backed CorporateActionApplicationService."""
    return CorporateActionApplicationService(postgres)


def parse_filing_as_of(
    as_of: Annotated[
        str | None,
        Query(
            description=(
                "Point-in-time cutoff on SEC accepted_at. Accepts a timezone-aware ISO-8601 "
                "timestamp (e.g., 2025-03-15T16:00:00Z) or YYYY-MM-DD (interpreted as "
                "end-of-day UTC)."
            ),
        ),
    ] = None,
) -> datetime | None:
    """Parse an optional filing PIT cutoff into a timezone-aware datetime."""
    if as_of is None:
        return None
    raw = as_of.strip()
    if not raw:
        raise InvalidQueryError("as_of must not be empty")
    if _DATE_ONLY_RE.match(raw):
        try:
            parsed_date = date.fromisoformat(raw)
        except ValueError as exc:
            raise InvalidQueryError(f"Invalid as_of date '{raw}': {exc}") from exc
        return datetime(
            parsed_date.year,
            parsed_date.month,
            parsed_date.day,
            23,
            59,
            59,
            999999,
            tzinfo=UTC,
        )
    try:
        parsed_dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise InvalidQueryError(
            f"Invalid as_of timestamp '{raw}'; expected timezone-aware ISO-8601 timestamp "
            "or YYYY-MM-DD date"
        ) from exc
    if parsed_dt.tzinfo is None or parsed_dt.utcoffset() is None:
        raise InvalidQueryError(
            "as_of timestamp must be timezone-aware (e.g., 2025-03-15T16:00:00Z) "
            "or a bare YYYY-MM-DD date"
        )
    return parsed_dt


def get_universe_filter(
    exchanges: Annotated[list[UpperCodeStr] | None, Query()] = None,
    security_types: Annotated[list[SecurityType] | None, Query()] = None,
    currencies: Annotated[list[UpperCodeStr] | None, Query()] = None,
    countries: Annotated[list[UpperCodeStr] | None, Query()] = None,
    grain: Annotated[UniverseGrain, Query()] = UniverseGrain.LISTING,
    require_active_ticker: Annotated[bool, Query()] = False,
    preferred_exchanges: Annotated[list[UpperCodeStr] | None, Query()] = None,
) -> UniverseFilter:
    """Build a UniverseFilter from query parameters, preserving None for omitted collections."""
    return UniverseFilter(
        exchanges=tuple(exchanges) if exchanges is not None else None,
        security_types=tuple(security_types) if security_types is not None else None,
        currencies=tuple(currencies) if currencies is not None else None,
        countries=tuple(countries) if countries is not None else None,
        grain=grain,
        require_active_ticker=require_active_ticker,
        preferred_exchanges=(
            tuple(preferred_exchanges) if preferred_exchanges is not None else None
        ),
    )


CurationSvcDep = Annotated[SecurityMasterCurationService, Depends(get_curation_service)]
ResolutionSvcDep = Annotated[ResolutionService, Depends(get_resolution_service)]
LineageSvcDep = Annotated[LineageService, Depends(get_lineage_service)]
UniverseSvcDep = Annotated[UniverseService, Depends(get_universe_service)]
CorporateActionSvcDep = Annotated[
    CorporateActionApplicationService, Depends(get_corporate_action_service)
]
FilingAsOfDep = Annotated[datetime | None, Depends(parse_filing_as_of)]
UniverseFilterDep = Annotated[UniverseFilter, Depends(get_universe_filter)]

__all__ = [
    "CorporateActionSvcDep",
    "CurationSvcDep",
    "FilingAsOfDep",
    "LineageSvcDep",
    "ResolutionSvcDep",
    "UniverseFilterDep",
    "UniverseSvcDep",
    "get_corporate_action_service",
    "get_curation_service",
    "get_lineage_service",
    "get_resolution_service",
    "get_universe_filter",
    "get_universe_service",
    "parse_filing_as_of",
]
