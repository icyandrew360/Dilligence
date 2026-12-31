"""API request and response schemas for issuers and issuer history."""

from __future__ import annotations

from datetime import date, datetime
from typing import ClassVar
from uuid import UUID

from pydantic import Field

from sw.api.schemas.common import (
    ApiPatchModel,
    ApiRequestModel,
    ApiResponseModel,
    TemporalRequestModel,
    TemporalTransitionRequestModel,
)
from sw.security_master.domain.enums import IssuerStatus
from sw.security_master.domain.models.base import NonEmptyStr, UpperCodeStr
from sw.security_master.domain.models.issuer import (
    Issuer,
    IssuerCreate,
    IssuerHistory,
    IssuerHistoryCreate,
    IssuerHistoryInput,
    IssuerHistoryTransition,
    IssuerUpdate,
)


class IssuerCreateRequest(ApiRequestModel):
    """Create an issuer record."""

    status: IssuerStatus = IssuerStatus.ACTIVE

    def to_domain(self) -> IssuerCreate:
        return IssuerCreate.model_validate(self.model_dump())


class IssuerHistoryCreateRequest(TemporalRequestModel):
    """Create an issuer_history interval (issuer_id comes from the route path)."""

    legal_name: NonEmptyStr
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None

    def to_history_input(self) -> IssuerHistoryInput:
        return IssuerHistoryInput.model_validate(self.model_dump())

    def to_domain(self, issuer_id: UUID) -> IssuerHistoryCreate:
        return IssuerHistoryCreate.model_validate({**self.model_dump(), "issuer_id": issuer_id})


class IssuerWithHistoryCreateRequest(ApiRequestModel):
    """Atomically create an issuer together with its initial issuer_history record."""

    status: IssuerStatus = IssuerStatus.ACTIVE
    history: IssuerHistoryCreateRequest


class IssuerUpdateRequest(ApiPatchModel):
    """Strict PATCH schema for reference.issuer."""

    _non_nullable_fields: ClassVar[frozenset[str]] = frozenset({"status"})

    status: IssuerStatus | None = None

    def to_domain(self) -> IssuerUpdate:
        return IssuerUpdate.model_validate(self.model_dump(exclude_unset=True))


class IssuerHistoryTransitionRequest(TemporalTransitionRequestModel):
    """Strict transition schema for reference.issuer_history."""

    legal_name: NonEmptyStr
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None

    def to_domain(self) -> IssuerHistoryTransition:
        return IssuerHistoryTransition.model_validate(
            self.model_dump(exclude={"require_active"})
        )


class IssuerWithHistoryResponse(ApiResponseModel):
    """Response bundle for atomic issuer + initial issuer_history creation."""

    issuer: Issuer
    history: IssuerHistory


class IssuerSummaryResponse(ApiResponseModel):
    """Issuer directory summary combining issuer metadata, active/PIT history, and instrument count."""

    issuer_id: UUID
    status: IssuerStatus
    created_at: datetime
    updated_at: datetime
    legal_name: NonEmptyStr | None = None
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None
    history_valid_from: date | None = None
    history_valid_to: date | None = None
    instrument_count: int = Field(ge=0)


class IssuerSummaryPageResponse(ApiResponseModel):
    """Paginated response envelope for GET /api/v1/issuers/summaries."""

    items: list[IssuerSummaryResponse]
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
