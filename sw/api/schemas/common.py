"""Domain-agnostic shared API request and response schemas."""

from __future__ import annotations

from datetime import date
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, model_validator


class ApiRequestModel(BaseModel):
    """Strict immutable base model for HTTP request bodies (rejects unknown fields)."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ApiResponseModel(BaseModel):
    """Immutable base model for HTTP response bundles (decoupled from domain internals)."""

    model_config = ConfigDict(from_attributes=True, frozen=True)


class ApiPatchModel(ApiRequestModel):
    """Strict PATCH request model rejecting explicit nulls on non-nullable fields."""

    _non_nullable_fields: ClassVar[frozenset[str]] = frozenset()

    @model_validator(mode="after")
    def _reject_explicit_none_on_required_fields(self) -> ApiPatchModel:
        for field_name in self._non_nullable_fields:
            if field_name in self.model_fields_set and getattr(self, field_name) is None:
                raise ValueError(f"Field '{field_name}' cannot be explicitly set to None")
        return self


class TemporalRequestModel(ApiRequestModel):
    """Strict immutable base model for half-open [valid_from, valid_to) request payloads."""

    valid_from: date
    valid_to: date | None = None

    @model_validator(mode="after")
    def _validate_range(self) -> TemporalRequestModel:
        if self.valid_to is not None and self.valid_from >= self.valid_to:
            raise ValueError(
                f"valid_from ({self.valid_from}) must be strictly before "
                f"valid_to ({self.valid_to})"
            )
        return self


class TemporalTransitionRequestModel(ApiRequestModel):
    """Strict request base model for closing an active temporal row and opening its successor."""

    effective_date: date
    valid_to: date | None = None
    require_active: bool = False

    @model_validator(mode="after")
    def _validate_transition_range(self) -> TemporalTransitionRequestModel:
        if self.valid_to is not None and self.effective_date >= self.valid_to:
            raise ValueError(
                f"effective_date ({self.effective_date}) must be strictly before "
                f"valid_to ({self.valid_to})"
            )
        return self


class ProblemDetail(BaseModel):
    """RFC 9457 Problem Details error response payload."""

    type: str
    title: str
    status: int
    detail: str
    code: str
    instance: str | None = None
    constraint: str | None = None
    item_index: int | None = None
    matches: list[Any] | None = None
    errors: list[Any] | None = None


class CloseIntervalRequest(ApiRequestModel):
    """Request payload for closing an active temporal validity interval."""

    valid_to: date


class ServiceHealthStatus(BaseModel):
    """Health probe result for an individual backing service."""

    ok: bool
    latency_ms: float
    error: str | None = None


class HealthResponse(BaseModel):
    """Aggregated service health report for GET /health."""

    status: str
    services: dict[str, ServiceHealthStatus]
