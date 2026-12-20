"""Pydantic domain models for reference.listing and reference.listing_ticker."""

from __future__ import annotations

from datetime import date
from typing import ClassVar
from uuid import UUID

from pydantic import model_validator

from sw.security_master.domain.enums import DelistingReason, ListingStatus
from sw.security_master.domain.models.base import (
    AuditTimestampsMixin,
    DomainModel,
    TemporalRangeMixin,
    UpdateModel,
    UpperCodeStr,
)


class Listing(AuditTimestampsMixin):
    listing_id: UUID
    instrument_id: UUID
    exchange: UpperCodeStr
    currency: UpperCodeStr
    is_primary: bool
    status: ListingStatus
    listed_date: date | None = None
    delisted_date: date | None = None
    delisting_reason: DelistingReason | None = None


class ListingCreate(DomainModel):
    instrument_id: UUID
    exchange: UpperCodeStr
    currency: UpperCodeStr
    is_primary: bool = False
    status: ListingStatus = ListingStatus.ACTIVE
    listed_date: date | None = None
    delisted_date: date | None = None
    delisting_reason: DelistingReason | None = None

    @model_validator(mode="after")
    def _validate_listing_dates(self) -> ListingCreate:
        if (
            self.listed_date is not None
            and self.delisted_date is not None
            and self.listed_date > self.delisted_date
        ):
            raise ValueError(
                f"listed_date ({self.listed_date}) cannot be after "
                f"delisted_date ({self.delisted_date})"
            )
        return self


class ListingUpdate(UpdateModel):
    """Partial update model for reference.listing (exchange is immutable after creation)."""

    _non_nullable_fields: ClassVar[frozenset[str]] = frozenset(
        {"currency", "is_primary", "status"}
    )

    currency: UpperCodeStr | None = None
    is_primary: bool | None = None
    status: ListingStatus | None = None
    listed_date: date | None = None
    delisted_date: date | None = None
    delisting_reason: DelistingReason | None = None

    @model_validator(mode="after")
    def _validate_listing_dates(self) -> ListingUpdate:
        if (
            self.listed_date is not None
            and self.delisted_date is not None
            and self.listed_date > self.delisted_date
        ):
            raise ValueError(
                f"listed_date ({self.listed_date}) cannot be after "
                f"delisted_date ({self.delisted_date})"
            )
        return self


class ListingTicker(TemporalRangeMixin, AuditTimestampsMixin):
    listing_ticker_id: UUID
    listing_id: UUID
    exchange: UpperCodeStr
    ticker: UpperCodeStr


class ListingTickerCreate(TemporalRangeMixin):
    """Create payload for reference.listing_ticker (exchange is resolved from reference.listing)."""

    listing_id: UUID
    ticker: UpperCodeStr


class ListingTickerTransition(DomainModel):
    """Payload for atomically closing an active ticker and opening the replacement ticker."""

    ticker: UpperCodeStr
    effective_date: date
    valid_to: date | None = None

    @model_validator(mode="after")
    def _validate_transition_range(self) -> ListingTickerTransition:
        if self.valid_to is not None and self.effective_date >= self.valid_to:
            raise ValueError(
                f"effective_date ({self.effective_date}) must be strictly before "
                f"valid_to ({self.valid_to})"
            )
        return self
