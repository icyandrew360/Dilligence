from typing import Annotated

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse

from sw.security_master.database.db import DatabaseManager, get_db

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check(manager: Annotated[DatabaseManager, Depends(get_db)]) -> JSONResponse:
    report = await manager.health()
    code = (
        status.HTTP_200_OK
        if report["status"] == "ok"
        else status.HTTP_503_SERVICE_UNAVAILABLE
    )
    return JSONResponse(status_code=code, content=report)
