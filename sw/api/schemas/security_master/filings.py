"""API request and response schemas for regulatory filings."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from pydantic import AwareDatetime, ConfigDict

from sw.api.schemas.common import ApiRequestModel
from sw.security_master.domain.models.base import DomainModel, NonEmptyStr, UpperCodeStr
from sw.security_master.domain.models.filing import Filing, FilingCreate, FilingUpdate


class FilingCreateRequest(FilingCreate):
    """Strict POST schema for reference.filing."""

    model_config = ConfigDict(extra="forbid", frozen=True)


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


class FilingUpdateRequest(FilingUpdate):
    """Strict PATCH schema for reference.filing."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class FilingUpsertResponse(DomainModel):
    """Response bundle reporting the upserted filing and whether it was newly created."""

    filing: Filing
    created: bool
