"""Health check route."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response, status

from sw.api.schemas.common import HealthResponse
from sw.security_master.database.db import DatabaseManager, get_db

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
    manager: Annotated[DatabaseManager, Depends(get_db)],
) -> HealthResponse:
    report = HealthResponse.model_validate(await manager.health())
    if report.status != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return report
