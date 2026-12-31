"""Aggregated router for all Security Master API v1 endpoints."""

from fastapi import APIRouter

from sw.api.routes.security_master.corporate_actions import (
    router as corporate_actions_router,
)
from sw.api.routes.security_master.errors import (
    SECURITY_MASTER_ERROR_REGISTRATION,
    map_security_master_error,
)
from sw.api.routes.security_master.filings import router as filings_router
from sw.api.routes.security_master.instruments import router as instruments_router
from sw.api.routes.security_master.issuers import router as issuers_router
from sw.api.routes.security_master.lineage import router as lineage_router
from sw.api.routes.security_master.listings import router as listings_router
from sw.api.routes.security_master.resolution import router as resolution_router
from sw.api.routes.security_master.universe import router as universe_router

security_master_router = APIRouter()
security_master_router.include_router(issuers_router)
security_master_router.include_router(instruments_router)
security_master_router.include_router(listings_router)
security_master_router.include_router(resolution_router)
security_master_router.include_router(lineage_router)
security_master_router.include_router(filings_router)
security_master_router.include_router(universe_router)
security_master_router.include_router(corporate_actions_router)

__all__ = [
    "SECURITY_MASTER_ERROR_REGISTRATION",
    "map_security_master_error",
    "security_master_router",
]

