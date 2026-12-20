"""Shared platform-wide API schemas package."""

from sw.api.schemas.common import (
    ApiRequestModel,
    CloseIntervalRequest,
    HealthResponse,
    ProblemDetail,
    ServiceHealthStatus,
    TemporalRequestModel,
)

__all__ = [
    "ApiRequestModel",
    "CloseIntervalRequest",
    "HealthResponse",
    "ProblemDetail",
    "ServiceHealthStatus",
    "TemporalRequestModel",
]
