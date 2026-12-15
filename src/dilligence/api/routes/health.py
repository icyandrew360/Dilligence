"""Health check routes for PostgreSQL and ClickHouse connectivity."""

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from dilligence.db import DatabaseManager, get_db

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check(manager: DatabaseManager = Depends(get_db)) -> JSONResponse:
    report = await manager.health()
    code = (
        status.HTTP_200_OK
        if report["status"] == "ok"
        else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    return JSONResponse(status_code=code, content=report)
