"""Pydantic domain models for reference.filing."""

from __future__ import annotations

from datetime import date
from typing import ClassVar
from uuid import UUID

from pydantic import AwareDatetime

from sw.security_master.domain.models.base import (
    AuditTimestampsMixin,
    DomainModel,
    NonEmptyStr,
    UpdateModel,
    UpperCodeStr,
)


class Filing(AuditTimestampsMixin):
    filing_id: UUID
    issuer_id: UUID
    accession_number: NonEmptyStr
    filing_type: UpperCodeStr
    period_end_date: date | None = None
    filing_date: date
    accepted_at: AwareDatetime
    source_url: NonEmptyStr | None = None


class FilingCreate(DomainModel):
    issuer_id: UUID
    accession_number: NonEmptyStr
    filing_type: UpperCodeStr
    period_end_date: date | None = None
    filing_date: date
    accepted_at: AwareDatetime
    source_url: NonEmptyStr | None = None


class FilingUpdate(UpdateModel):
    _non_nullable_fields: ClassVar[frozenset[str]] = frozenset(
        {"filing_type", "filing_date", "accepted_at"}
    )

    filing_type: UpperCodeStr | None = None
    period_end_date: date | None = None
    filing_date: date | None = None
    accepted_at: AwareDatetime | None = None
    source_url: NonEmptyStr | None = None


class FilingBulkUpsertMismatch(DomainModel):
    """Existing filing whose immutable fields (issuer_id or accepted_at) differed from incoming."""

    accession_number: NonEmptyStr
    existing_issuer_id: UUID
    incoming_issuer_id: UUID
    existing_accepted_at: AwareDatetime
    incoming_accepted_at: AwareDatetime


class FilingBulkUpsertResult(DomainModel):
    """Per-batch outcome summary from FilingRepository.bulk_upsert_filings."""

    inserted: int = 0
    updated: int = 0
    noop: int = 0
    mismatches: tuple[FilingBulkUpsertMismatch, ...] = ()
