"""Aggregated /api/v1 router combining domain route packages."""

from typing import Any

from fastapi import APIRouter

from sw.api.errors import PROBLEM_MEDIA_TYPE
from sw.api.routes.security_master import security_master_router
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
api_v1_router.include_router(security_master_router)

__all__ = ["api_v1_router"]
