"""API request schemas for financial instruments and security identifiers."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from pydantic import ConfigDict

from sw.api.schemas.common import ApiRequestModel, TemporalRequestModel
from sw.api.schemas.security_master.common import CaseInsensitiveSecurityIdentifierType
from sw.security_master.domain.enums import InstrumentStatus, SecurityType
from sw.security_master.domain.models.base import NonEmptyStr, UpperCodeStr
from sw.security_master.domain.models.identifier import (
    SecurityIdentifierCreate,
    SecurityIdentifierTransition,
)
from sw.security_master.domain.models.instrument import InstrumentCreate, InstrumentUpdate


class InstrumentCreateRequest(ApiRequestModel):
    """Create a financial instrument under an issuer (issuer_id comes from the path)."""

    security_type: SecurityType
    share_class: NonEmptyStr | None = None
    share_class_figi: UpperCodeStr | None = None
    is_primary: bool = False
    status: InstrumentStatus = InstrumentStatus.ACTIVE
    replace_primary: bool = False

    def to_domain(self, issuer_id: UUID) -> InstrumentCreate:
        return InstrumentCreate.model_validate(
            {**self.model_dump(exclude={"replace_primary"}), "issuer_id": issuer_id}
        )


class InstrumentUpdateRequest(InstrumentUpdate):
    """Strict PATCH schema for reference.instrument."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class SecurityIdentifierCreateRequest(TemporalRequestModel):
    """Create a temporal security_identifier interval (instrument_id comes from the path)."""

    identifier_type: CaseInsensitiveSecurityIdentifierType
    identifier_value: UpperCodeStr

    def to_domain(self, instrument_id: UUID) -> SecurityIdentifierCreate:
        return SecurityIdentifierCreate.model_validate(
            {**self.model_dump(), "instrument_id": instrument_id}
        )


class SecurityIdentifierTransitionRequest(SecurityIdentifierTransition):
    """Strict transition schema for instrument-level security identifiers."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    identifier_type: CaseInsensitiveSecurityIdentifierType
    require_active: bool = False

    def to_domain(self) -> SecurityIdentifierTransition:
        return SecurityIdentifierTransition.model_validate(
            self.model_dump(exclude={"require_active"})
        )


class CloseActiveSecurityIdentifierRequest(ApiRequestModel):
    """Close an active security_identifier matching (instrument_id, identifier_type)."""

    identifier_type: CaseInsensitiveSecurityIdentifierType
    valid_to: date
    identifier_value: UpperCodeStr | None = None
