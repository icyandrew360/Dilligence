"""API request and response schemas for issuers and issuer history."""

from __future__ import annotations

from datetime import date

from pydantic import ConfigDict, model_validator

from sw.api.schemas.common import ApiRequestModel
from sw.security_master.domain.enums import IssuerStatus
from sw.security_master.domain.models.base import DomainModel, NonEmptyStr, UpperCodeStr
from sw.security_master.domain.models.issuer import (
    Issuer,
    IssuerHistory,
    IssuerHistoryInput,
    IssuerHistoryTransition,
    IssuerUpdate,
)


class IssuerCreateRequest(ApiRequestModel):
    """Create an issuer record."""

    status: IssuerStatus = IssuerStatus.ACTIVE


class IssuerHistoryCreateRequest(ApiRequestModel):
    """Create an issuer_history interval (issuer_id comes from the route path)."""

    legal_name: NonEmptyStr
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None
    valid_from: date
    valid_to: date | None = None

    @model_validator(mode="after")
    def _validate_range(self) -> IssuerHistoryCreateRequest:
        if self.valid_to is not None and self.valid_from >= self.valid_to:
            raise ValueError(
                f"valid_from ({self.valid_from}) must be strictly before "
                f"valid_to ({self.valid_to})"
            )
        return self

    def to_history_input(self) -> IssuerHistoryInput:
        return IssuerHistoryInput(
            legal_name=self.legal_name,
            cik=self.cik,
            country=self.country,
            valid_from=self.valid_from,
            valid_to=self.valid_to,
        )


class IssuerWithHistoryCreateRequest(ApiRequestModel):
    """Atomically create an issuer together with its initial issuer_history record."""

    status: IssuerStatus = IssuerStatus.ACTIVE
    history: IssuerHistoryCreateRequest


class IssuerUpdateRequest(IssuerUpdate):
    """Strict PATCH schema for reference.issuer."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class IssuerHistoryTransitionRequest(IssuerHistoryTransition):
    """Strict transition schema for reference.issuer_history."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    require_active: bool = False


class IssuerWithHistoryResponse(DomainModel):
    """Response bundle for atomic issuer + initial issuer_history creation."""

    issuer: Issuer
    history: IssuerHistory
