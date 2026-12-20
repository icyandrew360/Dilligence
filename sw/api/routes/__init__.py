"""Aggregated /api/v1 router combining all Security Master route modules."""

from fastapi import APIRouter

from sw.api.routes.filings import router as filings_router
from sw.api.routes.instruments import router as instruments_router
from sw.api.routes.issuers import router as issuers_router
from sw.api.routes.lineage import router as lineage_router
from sw.api.routes.listings import router as listings_router
from sw.api.routes.resolution import router as resolution_router
from sw.api.routes.universe import router as universe_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(issuers_router)
api_v1_router.include_router(instruments_router)
api_v1_router.include_router(listings_router)
api_v1_router.include_router(resolution_router)
api_v1_router.include_router(lineage_router)
api_v1_router.include_router(filings_router)
api_v1_router.include_router(universe_router)

__all__ = ["api_v1_router"]
