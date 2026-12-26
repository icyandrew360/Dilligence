"""Pydantic domain models and CIK normalization rules for issuers and issuer history."""

from __future__ import annotations

from datetime import date
from typing import ClassVar
from uuid import UUID

from pydantic import model_validator

from sw.security_master.domain.enums import IssuerStatus
from sw.security_master.domain.exceptions import InvalidQueryError
from sw.security_master.domain.models.base import (
    AuditTimestampsMixin,
    DomainModel,
    NonEmptyStr,
    TemporalRangeMixin,
    UpdateModel,
    UpperCodeStr,
)


def _extract_cik_digits(raw: str) -> str | None:
    """Return raw ASCII digit string (<=10 digits) after optional 'CIK' prefix, or None."""
    cleaned = raw.strip()
    if cleaned.upper().startswith("CIK"):
        cleaned = cleaned[3:].strip()
    if cleaned and cleaned.isascii() and cleaned.isdigit() and len(cleaned) <= 10:
        return cleaned
    return None


def normalize_cik(value: str | int) -> str:
    """Strictly normalize an SEC CIK (int or string) to a canonical 10-digit zero-padded string."""
    if isinstance(value, bool):
        raise TypeError(f"Invalid CIK value: {value!r}")
    if isinstance(value, int):
        if value < 0 or value > 9_999_999_999:
            raise ValueError(f"CIK integer out of 10-digit range: {value}")
        return f"{value:010d}"

    digits = _extract_cik_digits(value)
    if digits is None:
        raise ValueError(f"Invalid SEC CIK: {value!r}")
    return digits.zfill(10)


def canonicalize_cik(cik: str) -> str:
    """Normalize numeric SEC CIKs (with optional 'CIK' prefix) to 10-digit zero-padded form.

    Non-numeric strings are preserved after stripping whitespace for permissive domain usage.
    """
    stripped = cik.strip()
    if not stripped:
        raise InvalidQueryError("cik must not be empty or whitespace")
    digits = _extract_cik_digits(stripped)
    if digits is not None:
        return digits.zfill(10)
    return stripped


def cik_lookup_variants(cik: str) -> list[str]:
    """Return canonical 10-digit + unpadded lookup variants for SEC CIK queries.

    Accepts optional leading ``CIK`` prefix (case-insensitive) to match ingestion
    normalization while preserving non-numeric strings for permissive lookups.
    """
    stripped = cik.strip()
    if not stripped:
        raise InvalidQueryError("cik must not be empty or whitespace")
    digits = _extract_cik_digits(stripped)
    if digits is not None:
        padded = digits.zfill(10)
        unpadded = digits.lstrip("0") or "0"
        variants: list[str] = []
        for candidate in (padded, digits, unpadded, stripped):
            if candidate not in variants:
                variants.append(candidate)
        return variants
    return [stripped]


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
