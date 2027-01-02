"""API response schemas for survivorship-bias-free point-in-time universe queries."""

from __future__ import annotations

from datetime import date

from pydantic import Field

from sw.api.schemas.common import ApiResponseModel
from sw.security_master.domain.enums import UniverseGrain


class UniverseTimelineBucketResponse(ApiResponseModel):
    """Single sampled historical date bucket with active listing/instrument count."""

    bucket_date: date
    active_count: int = Field(ge=0)


class UniverseTimelineResponse(ApiResponseModel):
    """Bucketed historical listing/instrument density envelope for GET /api/v1/universe/timeline."""

    start_date: date
    end_date: date
    earliest_listed_date: date | None = None
    max_active_count: int = Field(ge=0)
    grain: UniverseGrain
    buckets: list[UniverseTimelineBucketResponse]
