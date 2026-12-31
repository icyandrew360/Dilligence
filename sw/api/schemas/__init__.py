"""Shared platform-wide API schemas package."""

from sw.api.schemas.common import (
    ApiPatchModel,
    ApiRequestModel,
    ApiResponseModel,
    CloseIntervalRequest,
    HealthResponse,
    ProblemDetail,
    ServiceHealthStatus,
    TemporalRequestModel,
    TemporalTransitionRequestModel,
)

__all__ = [
    "ApiPatchModel",
    "ApiRequestModel",
    "ApiResponseModel",
    "CloseIntervalRequest",
    "HealthResponse",
    "ProblemDetail",
    "ServiceHealthStatus",
    "TemporalRequestModel",
    "TemporalTransitionRequestModel",
]
