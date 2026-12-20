"""Aggregated /api/v1 router combining all Security Master route modules."""

from typing import Any

from fastapi import APIRouter

from sw.api.errors import PROBLEM_MEDIA_TYPE
from sw.api.routes.filings import router as filings_router
from sw.api.routes.instruments import router as instruments_router
from sw.api.routes.issuers import router as issuers_router
from sw.api.routes.lineage import router as lineage_router
from sw.api.routes.listings import router as listings_router
from sw.api.routes.resolution import router as resolution_router
from sw.api.routes.universe import router as universe_router
from sw.api.schemas.common import ProblemDetail

_PROBLEM_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {
        "model": ProblemDetail,
        "description": "Resource not found",
        "content": {PROBLEM_MEDIA_TYPE: {}},
    },
    409: {
        "model": ProblemDetail,
        "description": "Domain conflict (overlap, duplicate, ambiguity, or FK violation)",
        "content": {PROBLEM_MEDIA_TYPE: {}},
    },
    422: {
        "model": ProblemDetail,
        "description": "Validation or domain constraint error",
        "content": {PROBLEM_MEDIA_TYPE: {}},
    },
    503: {
        "model": ProblemDetail,
        "description": "Database service temporarily unavailable",
        "content": {PROBLEM_MEDIA_TYPE: {}},
    },
}

api_v1_router = APIRouter(prefix="/api/v1", responses=_PROBLEM_RESPONSES)
api_v1_router.include_router(issuers_router)
api_v1_router.include_router(instruments_router)
api_v1_router.include_router(listings_router)
api_v1_router.include_router(resolution_router)
api_v1_router.include_router(lineage_router)
api_v1_router.include_router(filings_router)
api_v1_router.include_router(universe_router)

__all__ = ["api_v1_router"]
