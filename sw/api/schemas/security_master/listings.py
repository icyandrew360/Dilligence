"""API request and response schemas for listings, tickers, and listing identifiers."""

from __future__ import annotations

from datetime import date
from typing import ClassVar
from uuid import UUID

from pydantic import model_validator

from sw.api.schemas.common import (
    ApiPatchModel,
    ApiRequestModel,
    ApiResponseModel,
    TemporalRequestModel,
    TemporalTransitionRequestModel,
)
from sw.api.schemas.security_master.common import CaseInsensitiveListingIdentifierType
from sw.security_master.domain.enums import DelistingReason, ListingStatus
from sw.security_master.domain.models.base import UpperCodeStr
from sw.security_master.domain.models.identifier import (
    ListingIdentifierCreate,
    ListingIdentifierTransition,
)
from sw.security_master.domain.models.listing import (
    Listing,
    ListingCreate,
    ListingTicker,
    ListingTickerCreate,
    ListingTickerTransition,
    ListingUpdate,
)


class ListingCreateRequest(ApiRequestModel):
    """Create a listing under an instrument (instrument_id comes from the path)."""

    exchange: UpperCodeStr
    currency: UpperCodeStr
    is_primary: bool = False
    status: ListingStatus = ListingStatus.ACTIVE
    listed_date: date | None = None
    delisted_date: date | None = None
    delisting_reason: DelistingReason | None = None
    replace_primary: bool = False

    @model_validator(mode="after")
    def _validate_listing_dates(self) -> ListingCreateRequest:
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

    def to_domain(self, instrument_id: UUID) -> ListingCreate:
        return ListingCreate.model_validate(
            {
                **self.model_dump(exclude={"replace_primary"}),
                "instrument_id": instrument_id,
            }
        )


class ListingWithTickerCreateRequest(ListingCreateRequest):
    """Atomically create a listing together with its initial ticker interval."""

    ticker: UpperCodeStr
    ticker_valid_from: date | None = None
    ticker_valid_to: date | None = None

    @model_validator(mode="after")
    def _validate_ticker_dates(self) -> ListingWithTickerCreateRequest:
        effective_from = self.ticker_valid_from or self.listed_date
        if effective_from is None:
            raise ValueError("ticker_valid_from must be provided when listed_date is null")
        if self.ticker_valid_to is not None and effective_from >= self.ticker_valid_to:
            raise ValueError(
                f"ticker_valid_from ({effective_from}) must be strictly before "
                f"ticker_valid_to ({self.ticker_valid_to})"
            )
        return self

    def to_domain(self, instrument_id: UUID) -> ListingCreate:
        return ListingCreate.model_validate(
            {
                **self.model_dump(
                    exclude={
                        "replace_primary",
                        "ticker",
                        "ticker_valid_from",
                        "ticker_valid_to",
                    }
                ),
                "instrument_id": instrument_id,
            }
        )


class ListingWithTickerResponse(ApiResponseModel):
    """Response bundle for atomic listing + initial ticker creation."""

    listing: Listing
    ticker: ListingTicker


class ListingUpdateRequest(ApiPatchModel):
    """Strict PATCH schema for reference.listing."""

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
    def _validate_listing_dates(self) -> ListingUpdateRequest:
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

    def to_domain(self) -> ListingUpdate:
        return ListingUpdate.model_validate(self.model_dump(exclude_unset=True))


class ListingDelistRequest(ApiRequestModel):
    """Payload for atomically delisting a listing and closing open temporal children."""

    delisted_date: date
    reason: DelistingReason | None = None
    close_active_tickers: bool = True
    close_active_identifiers: bool = True


class ListingTickerCreateRequest(TemporalRequestModel):
    """Create a temporal ticker interval (listing_id comes from the path)."""

    ticker: UpperCodeStr

    def to_domain(self, listing_id: UUID) -> ListingTickerCreate:
        return ListingTickerCreate.model_validate({**self.model_dump(), "listing_id": listing_id})


class ListingTickerTransitionRequest(TemporalTransitionRequestModel):
    """Strict transition schema for reference.listing_ticker."""

    ticker: UpperCodeStr

    def to_domain(self) -> ListingTickerTransition:
        return ListingTickerTransition.model_validate(
            self.model_dump(exclude={"require_active"})
        )


class ListingIdentifierCreateRequest(TemporalRequestModel):
    """Create a temporal listing_identifier interval (listing_id comes from the path)."""

    identifier_type: CaseInsensitiveListingIdentifierType
    identifier_value: UpperCodeStr

    def to_domain(self, listing_id: UUID) -> ListingIdentifierCreate:
        return ListingIdentifierCreate.model_validate(
            {**self.model_dump(), "listing_id": listing_id}
        )


class ListingIdentifierTransitionRequest(TemporalTransitionRequestModel):
    """Strict transition schema for reference.listing_identifier."""

    identifier_type: CaseInsensitiveListingIdentifierType
    identifier_value: UpperCodeStr

    def to_domain(self) -> ListingIdentifierTransition:
        return ListingIdentifierTransition.model_validate(
            self.model_dump(exclude={"require_active"})
        )


class CloseActiveListingIdentifierRequest(ApiRequestModel):
    """Close an active listing_identifier matching (listing_id, identifier_type)."""

    identifier_type: CaseInsensitiveListingIdentifierType
    valid_to: date
