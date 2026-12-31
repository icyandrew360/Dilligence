"""Health check route."""

from __future__ import annotations

from fastapi import APIRouter, Response, status

from sw.api.dependencies.common import DatabaseDep
from sw.api.schemas.common import HealthResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={
        status.HTTP_503_SERVICE_UNAVAILABLE: {
            "model": HealthResponse,
            "description": "One or more backing services are degraded",
        }
    },
)
async def health_check(
    response: Response,
    manager: DatabaseDep,
) -> HealthResponse:
    report = HealthResponse.model_validate(await manager.health())
    if report.status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
