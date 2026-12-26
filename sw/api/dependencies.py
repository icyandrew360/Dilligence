"""FastAPI dependency providers for Security Master UoW, services, and PIT query parsing."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import Depends, Query

from sw.core.database import PostgresClient, get_postgres
from sw.security_master.application import (
    CorporateActionApplicationService,
    LineageService,
    ResolutionService,
    UniverseFilter,
    UniverseService,
)
from sw.security_master.domain.enums import SecurityType, UniverseGrain
from sw.security_master.domain.exceptions import InvalidQueryError
from sw.security_master.domain.models.base import UpperCodeStr
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork

_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

PostgresDep = Annotated[PostgresClient, Depends(get_postgres)]


async def get_uow(
    postgres: PostgresDep,
) -> AsyncIterator[SecurityMasterUnitOfWork]:
    """Yield a read-write transactional SecurityMasterUnitOfWork scoped to a single request."""
    async with SecurityMasterUnitOfWork(postgres) as uow:
        yield uow


async def get_read_uow(
    postgres: PostgresDep,
) -> AsyncIterator[SecurityMasterUnitOfWork]:
    """Yield a READ ONLY, REPEATABLE READ SecurityMasterUnitOfWork for GET routes."""
    async with SecurityMasterUnitOfWork(
        postgres,
        read_only=True,
        repeatable_read=True,
    ) as uow:
        yield uow


def get_resolution_service(postgres: PostgresDep) -> ResolutionService:
    """Return a pool-backed point-in-time ResolutionService."""
    return ResolutionService(postgres)


def get_lineage_service(postgres: PostgresDep) -> LineageService:
    """Return a pool-backed corporate-action LineageService."""
    return LineageService(postgres)


def get_universe_service(postgres: PostgresDep) -> UniverseService:
    """Return a pool-backed survivorship-bias-free UniverseService."""
    return UniverseService(postgres)


def get_corporate_action_service() -> CorporateActionApplicationService:
    """Return a stateless CorporateActionApplicationService for request-scoped UoW execution."""
    return CorporateActionApplicationService()


def resolve_as_of_date(
    as_of: Annotated[
        date | None,
        Query(
            description=(
                "Point-in-time date (YYYY-MM-DD). Defaults to today's UTC date when omitted."
            ),
        ),
    ] = None,
) -> date:
    """Return the requested point-in-time date or today's UTC date."""
    return as_of if as_of is not None else datetime.now(UTC).date()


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


UoWDep = Annotated[SecurityMasterUnitOfWork, Depends(get_uow)]
ReadUoWDep = Annotated[SecurityMasterUnitOfWork, Depends(get_read_uow)]
ResolutionSvcDep = Annotated[ResolutionService, Depends(get_resolution_service)]
LineageSvcDep = Annotated[LineageService, Depends(get_lineage_service)]
UniverseSvcDep = Annotated[UniverseService, Depends(get_universe_service)]
CorporateActionSvcDep = Annotated[
    CorporateActionApplicationService, Depends(get_corporate_action_service)
]
AsOfDateDep = Annotated[date, Depends(resolve_as_of_date)]
FilingAsOfDep = Annotated[datetime | None, Depends(parse_filing_as_of)]
UniverseFilterDep = Annotated[UniverseFilter, Depends(get_universe_filter)]
