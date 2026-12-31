"""API request schemas for financial instruments and security identifiers."""

from __future__ import annotations

from datetime import date
from typing import ClassVar
from uuid import UUID

from pydantic import model_validator

from sw.api.schemas.common import (
    ApiPatchModel,
    ApiRequestModel,
    TemporalRequestModel,
    TemporalTransitionRequestModel,
)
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


class InstrumentUpdateRequest(ApiPatchModel):
    """Strict PATCH schema for reference.instrument."""

    _non_nullable_fields: ClassVar[frozenset[str]] = frozenset(
        {"security_type", "is_primary", "status"}
    )

    security_type: SecurityType | None = None
    share_class: NonEmptyStr | None = None
    share_class_figi: UpperCodeStr | None = None
    is_primary: bool | None = None
    status: InstrumentStatus | None = None

    def to_domain(self) -> InstrumentUpdate:
        return InstrumentUpdate.model_validate(self.model_dump(exclude_unset=True))


class SecurityIdentifierCreateRequest(TemporalRequestModel):
    """Create a temporal security_identifier interval (instrument_id comes from the path)."""

    identifier_type: CaseInsensitiveSecurityIdentifierType
    identifier_value: UpperCodeStr

    def to_domain(self, instrument_id: UUID) -> SecurityIdentifierCreate:
        return SecurityIdentifierCreate.model_validate(
            {**self.model_dump(), "instrument_id": instrument_id}
        )


class SecurityIdentifierTransitionRequest(TemporalTransitionRequestModel):
    """Strict transition schema for instrument-level security identifiers."""

    identifier_type: CaseInsensitiveSecurityIdentifierType
    identifier_value: UpperCodeStr
    previous_identifier_id: UUID | None = None
    previous_value: UpperCodeStr | None = None

    @model_validator(mode="after")
    def _validate_previous_selector(self) -> SecurityIdentifierTransitionRequest:
        if self.previous_identifier_id is not None and self.previous_value is not None:
            raise ValueError(
                "Specify at most one of previous_identifier_id or previous_value"
            )
        return self

    def to_domain(self) -> SecurityIdentifierTransition:
        return SecurityIdentifierTransition.model_validate(
            self.model_dump(exclude={"require_active"})
        )


class CloseActiveSecurityIdentifierRequest(ApiRequestModel):
    """Close an active security_identifier matching (instrument_id, identifier_type)."""

    identifier_type: CaseInsensitiveSecurityIdentifierType
    valid_to: date
    identifier_value: UpperCodeStr | None = None
