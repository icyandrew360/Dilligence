"""API request and response schemas for single and batch PIT resolution."""

from __future__ import annotations

from datetime import date

from pydantic import Field

from sw.api.schemas.common import ApiRequestModel, ApiResponseModel
from sw.api.schemas.security_master.common import CaseInsensitiveResolutionIdentifierType
from sw.security_master.application.dto import (
    IdentifierLookupKey,
    ResolvedSecurity,
    TickerLookupKey,
)
from sw.security_master.domain.models.base import UpperCodeStr

MAX_RESOLUTION_BATCH_SIZE = 1000


class TickerLookupItem(ApiRequestModel):
    """Strict batch ticker lookup item rejecting unknown fields."""

    ticker: UpperCodeStr
    as_of_date: date
    exchange: UpperCodeStr | None = None

    def to_dto(self) -> TickerLookupKey:
        return TickerLookupKey.model_validate(self.model_dump())


class IdentifierLookupItem(ApiRequestModel):
    """Strict batch identifier lookup item rejecting unknown fields."""

    identifier_type: CaseInsensitiveResolutionIdentifierType
    identifier_value: UpperCodeStr
    as_of_date: date
    exchange: UpperCodeStr | None = None

    def to_dto(self) -> IdentifierLookupKey:
        return IdentifierLookupKey.model_validate(self.model_dump())


class BatchTickerResolveRequest(ApiRequestModel):
    """Batch point-in-time ticker resolution payload."""

    keys: list[TickerLookupItem] = Field(max_length=MAX_RESOLUTION_BATCH_SIZE)

    def to_lookup_keys(self) -> list[TickerLookupKey]:
        return [item.to_dto() for item in self.keys]


class BatchTickerResolveResponse(ApiResponseModel):
    """Order-preserving batch ticker resolution output (None for unmatched items)."""

    results: list[ResolvedSecurity | None]


class BatchIdentifierResolveRequest(ApiRequestModel):
    """Batch point-in-time mixed-scheme identifier resolution payload."""

    keys: list[IdentifierLookupItem] = Field(max_length=MAX_RESOLUTION_BATCH_SIZE)
    resolve_canonical_listing: bool = False
    preferred_exchanges: list[UpperCodeStr] | None = None

    def to_lookup_keys(self) -> list[IdentifierLookupKey]:
        return [item.to_dto() for item in self.keys]


class BatchIdentifierResolveResponse(ApiResponseModel):
    """Order-preserving batch identifier resolution output (None for unmatched items)."""

    results: list[ResolvedSecurity | None]
