"""API request schemas for financial instruments and security identifiers."""

from __future__ import annotations

from datetime import date

from pydantic import ConfigDict, model_validator

from sw.api.schemas.common import ApiRequestModel
from sw.security_master.domain.enums import (
    InstrumentStatus,
    SecurityIdentifierType,
    SecurityType,
)
from sw.security_master.domain.models.base import NonEmptyStr, UpperCodeStr
from sw.security_master.domain.models.identifier import SecurityIdentifierTransition
from sw.security_master.domain.models.instrument import InstrumentUpdate


class InstrumentCreateRequest(ApiRequestModel):
    """Create a financial instrument under an issuer (issuer_id comes from the path)."""

    security_type: SecurityType
    share_class: NonEmptyStr | None = None
    share_class_figi: UpperCodeStr | None = None
    is_primary: bool = False
    status: InstrumentStatus = InstrumentStatus.ACTIVE
    replace_primary: bool = False


class InstrumentUpdateRequest(InstrumentUpdate):
    """Strict PATCH schema for reference.instrument."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class SecurityIdentifierCreateRequest(ApiRequestModel):
    """Create a temporal security_identifier interval (instrument_id comes from the path)."""

    identifier_type: SecurityIdentifierType
    identifier_value: UpperCodeStr
    valid_from: date
    valid_to: date | None = None

    @model_validator(mode="after")
    def _validate_range(self) -> SecurityIdentifierCreateRequest:
        if self.valid_to is not None and self.valid_from >= self.valid_to:
            raise ValueError(
                f"valid_from ({self.valid_from}) must be strictly before "
                f"valid_to ({self.valid_to})"
            )
        return self


class SecurityIdentifierTransitionRequest(SecurityIdentifierTransition):
    """Strict transition schema for instrument-level security identifiers."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    require_active: bool = False


class CloseActiveSecurityIdentifierRequest(ApiRequestModel):
    """Close an active security_identifier matching (instrument_id, identifier_type)."""

    identifier_type: SecurityIdentifierType
    valid_to: date
    identifier_value: UpperCodeStr | None = None
