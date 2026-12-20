"""Shared API request/response schemas."""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel, ConfigDict


class ApiRequestModel(BaseModel):
    """Strict immutable base model for HTTP request bodies (rejects unknown fields)."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ProblemDetail(BaseModel):
    """RFC 9457 Problem Details error response payload."""

    type: str
    title: str
    status: int
    detail: str
    code: str
    constraint: str | None = None
    matches: list[Any] | None = None


class CloseIntervalRequest(ApiRequestModel):
    """Request payload for closing an active temporal validity interval."""

    valid_to: date
