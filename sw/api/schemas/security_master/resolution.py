"""API request and response schemas for single and batch PIT resolution."""

from __future__ import annotations

from pydantic import ConfigDict, Field

from sw.api.schemas.common import ApiRequestModel
from sw.security_master.domain.models.base import DomainModel, UpperCodeStr
from sw.security_master.services.models import (
    IdentifierLookupKey,
    ResolvedSecurity,
    TickerLookupKey,
)

MAX_RESOLUTION_BATCH_SIZE = 1000


class TickerLookupItem(TickerLookupKey):
    """Strict batch ticker lookup item rejecting unknown fields."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class IdentifierLookupItem(IdentifierLookupKey):
    """Strict batch identifier lookup item rejecting unknown fields."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class BatchTickerResolveRequest(ApiRequestModel):
    """Batch point-in-time ticker resolution payload."""

    keys: list[TickerLookupItem] = Field(max_length=MAX_RESOLUTION_BATCH_SIZE)


class BatchTickerResolveResponse(DomainModel):
    """Order-preserving batch ticker resolution output (None for unmatched items)."""

    results: list[ResolvedSecurity | None]


class BatchIdentifierResolveRequest(ApiRequestModel):
    """Batch point-in-time mixed-scheme identifier resolution payload."""

    keys: list[IdentifierLookupItem] = Field(max_length=MAX_RESOLUTION_BATCH_SIZE)
    resolve_canonical_listing: bool = False
    preferred_exchanges: list[UpperCodeStr] | None = None


class BatchIdentifierResolveResponse(DomainModel):
    """Order-preserving batch identifier resolution output (None for unmatched items)."""

    results: list[ResolvedSecurity | None]
