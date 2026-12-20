"""Pydantic domain models for reference.security_identifier and reference.listing_identifier."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from pydantic import model_validator

from sw.security_master.domain.enums import ListingIdentifierType, SecurityIdentifierType
from sw.security_master.domain.models.base import (
    AuditTimestampsMixin,
    DomainModel,
    TemporalRangeMixin,
    UpperCodeStr,
)


class SecurityIdentifier(TemporalRangeMixin, AuditTimestampsMixin):
    identifier_id: UUID
    instrument_id: UUID
    identifier_type: SecurityIdentifierType
    identifier_value: UpperCodeStr


class SecurityIdentifierCreate(TemporalRangeMixin):
    instrument_id: UUID
    identifier_type: SecurityIdentifierType
    identifier_value: UpperCodeStr


class SecurityIdentifierTransition(DomainModel):
    """Payload for atomically rolling over an instrument-level identifier."""

    identifier_type: SecurityIdentifierType
    identifier_value: UpperCodeStr
    effective_date: date
    valid_to: date | None = None
    previous_identifier_id: UUID | None = None
    previous_value: UpperCodeStr | None = None

    @model_validator(mode="after")
    def _validate_transition(self) -> SecurityIdentifierTransition:
        if self.valid_to is not None and self.effective_date >= self.valid_to:
            raise ValueError(
                f"effective_date ({self.effective_date}) must be strictly before "
                f"valid_to ({self.valid_to})"
            )
        if self.previous_identifier_id is not None and self.previous_value is not None:
            raise ValueError(
                "Specify at most one of previous_identifier_id or previous_value"
            )
        return self


class ListingIdentifier(TemporalRangeMixin, AuditTimestampsMixin):
    listing_identifier_id: UUID
    listing_id: UUID
    identifier_type: ListingIdentifierType
    identifier_value: UpperCodeStr


class ListingIdentifierCreate(TemporalRangeMixin):
    listing_id: UUID
    identifier_type: ListingIdentifierType
    identifier_value: UpperCodeStr


class ListingIdentifierTransition(DomainModel):
    """Payload for atomically rolling over a listing-level identifier."""

    identifier_type: ListingIdentifierType
    identifier_value: UpperCodeStr
    effective_date: date
    valid_to: date | None = None

    @model_validator(mode="after")
    def _validate_transition_range(self) -> ListingIdentifierTransition:
        if self.valid_to is not None and self.effective_date >= self.valid_to:
            raise ValueError(
                f"effective_date ({self.effective_date}) must be strictly before "
                f"valid_to ({self.valid_to})"
            )
        return self
