"""Pydantic domain models for reference.issuer and reference.issuer_history."""

from __future__ import annotations

from datetime import date
from typing import ClassVar
from uuid import UUID

from pydantic import model_validator

from sw.security_master.domain.enums import IssuerStatus
from sw.security_master.domain.models.base import (
    AuditTimestampsMixin,
    DomainModel,
    NonEmptyStr,
    TemporalRangeMixin,
    UpdateModel,
    UpperCodeStr,
)


class Issuer(AuditTimestampsMixin):
    issuer_id: UUID
    status: IssuerStatus


class IssuerCreate(DomainModel):
    status: IssuerStatus = IssuerStatus.ACTIVE


class IssuerUpdate(UpdateModel):
    _non_nullable_fields: ClassVar[frozenset[str]] = frozenset({"status"})

    status: IssuerStatus | None = None


class IssuerHistory(TemporalRangeMixin, AuditTimestampsMixin):
    issuer_history_id: UUID
    issuer_id: UUID
    legal_name: NonEmptyStr
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None


class IssuerHistoryInput(TemporalRangeMixin):
    """Initial issuer history payload used when creating an issuer and its history atomically."""

    legal_name: NonEmptyStr
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None


class IssuerHistoryCreate(IssuerHistoryInput):
    issuer_id: UUID


class IssuerHistoryTransition(DomainModel):
    """Payload for atomically closing an active issuer_history row and opening a new version."""

    legal_name: NonEmptyStr
    cik: NonEmptyStr | None = None
    country: UpperCodeStr | None = None
    effective_date: date
    valid_to: date | None = None

    @model_validator(mode="after")
    def _validate_transition_range(self) -> IssuerHistoryTransition:
        if self.valid_to is not None and self.effective_date >= self.valid_to:
            raise ValueError(
                f"effective_date ({self.effective_date}) must be strictly before "
                f"valid_to ({self.valid_to})"
            )
        return self
