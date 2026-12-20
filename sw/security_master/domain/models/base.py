"""Base Pydantic models, shared scalar constraints, and temporal mixins."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, ClassVar, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from sw.security_master.domain.exceptions import InvalidQueryError

T = TypeVar("T")

NonEmptyStr = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
UpperCodeStr = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, to_upper=True),
]


def normalize_code(value: str) -> str:
    """Trim and uppercase standardized lookup codes (ticker, exchange, ISIN, etc.)."""
    normalized = value.strip().upper()
    if not normalized:
        raise InvalidQueryError("Code value must not be empty or whitespace")
    return normalized


class DomainModel(BaseModel):
    """Immutable Pydantic v2 base model for Security Master domain objects."""

    model_config = ConfigDict(from_attributes=True, frozen=True)


class UpdateModel(DomainModel):
    """Base class for PATCH models that distinguish omitted fields from explicit None."""

    _non_nullable_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _reject_explicit_none_on_required_fields(self) -> UpdateModel:
        for field_name in self._non_nullable_fields:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Field '{field_name}' cannot be explicitly set to None")
        return self


class TemporalRangeMixin(DomainModel):
    """Half-open validity interval [valid_from, valid_to) with valid_to=None meaning active."""

    valid_from: date
    valid_to: date | None = None

    @model_validator(mode="after")
    def _validate_half_open_range(self) -> TemporalRangeMixin:
        if self.valid_to is not None and self.valid_from >= self.valid_to:
            raise ValueError(
                f"valid_from ({self.valid_from}) must be strictly before valid_to ({self.valid_to})"
            )
        return self


class AuditTimestampsMixin(DomainModel):
    """Standard audit timestamp columns managed by PostgreSQL defaults and triggers."""

    created_at: datetime
    updated_at: datetime


class TemporalTransitionResult(DomainModel, Generic[T]):
    """Outcome of an atomic temporal transition (close-and-open or idempotent no-op)."""

    closed: T | None = None
    opened: T
    changed: bool = True
