"""Domain-agnostic shared API request and response schemas."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator


class ApiRequestModel(BaseModel):
    """Strict immutable base model for HTTP request bodies (rejects unknown fields)."""

    model_config = ConfigDict(extra="forbid", frozen=True)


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
