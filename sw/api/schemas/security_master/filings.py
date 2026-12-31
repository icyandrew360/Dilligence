"""API request and response schemas for regulatory filings."""

from __future__ import annotations

from datetime import date
from typing import ClassVar
from uuid import UUID

from pydantic import AwareDatetime

from sw.api.schemas.common import ApiPatchModel, ApiRequestModel, ApiResponseModel
from sw.security_master.domain.models.base import NonEmptyStr, UpperCodeStr
from sw.security_master.domain.models.filing import Filing, FilingCreate, FilingUpdate


class FilingCreateRequest(ApiRequestModel):
    """Strict POST schema for reference.filing."""

    issuer_id: UUID
    accession_number: NonEmptyStr
    filing_type: UpperCodeStr
    period_end_date: date | None = None
    filing_date: date
    accepted_at: AwareDatetime
    source_url: NonEmptyStr | None = None

    def to_domain(self) -> FilingCreate:
        return FilingCreate.model_validate(self.model_dump())


class FilingUpsertRequest(ApiRequestModel):
    """Idempotent PUT payload for a filing (accession_number comes from the path)."""

    issuer_id: UUID
    filing_type: UpperCodeStr
    period_end_date: date | None = None
    filing_date: date
    accepted_at: AwareDatetime
    source_url: NonEmptyStr | None = None

    def to_domain(self, accession_number: str) -> FilingCreate:
        return FilingCreate.model_validate(
            {**self.model_dump(), "accession_number": accession_number}
        )


class FilingUpdateRequest(ApiPatchModel):
    """Strict PATCH schema for reference.filing."""

    _non_nullable_fields: ClassVar[frozenset[str]] = frozenset(
        {"filing_type", "filing_date", "accepted_at"}
    )

    filing_type: UpperCodeStr | None = None
    period_end_date: date | None = None
    filing_date: date | None = None
    accepted_at: AwareDatetime | None = None
    source_url: NonEmptyStr | None = None

    def to_domain(self) -> FilingUpdate:
        return FilingUpdate.model_validate(self.model_dump(exclude_unset=True))


class FilingUpsertResponse(ApiResponseModel):
    """Response bundle reporting the upserted filing and whether it was newly created."""

    filing: Filing
    created: bool
