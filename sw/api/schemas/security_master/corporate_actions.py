"""API request and response schemas for corporate actions & lifecycle maintenance."""

from __future__ import annotations

from datetime import date

from pydantic import Field

from sw.api.schemas.common import ApiRequestModel
from sw.security_master.domain.models.corporate_action import (
    CorporateActionApplyOptions,
    CorporateActionEventInput,
)

MAX_CORPORATE_ACTION_BATCH_SIZE = 1000


class CorporateActionApplyRequest(ApiRequestModel):
    """Apply a single corporate action event atomically."""

    event: CorporateActionEventInput
    dry_run: bool = False
    allow_historical_splice: bool = False

    def to_options(self) -> CorporateActionApplyOptions:
        return CorporateActionApplyOptions(
            dry_run=self.dry_run,
            allow_historical_splice=self.allow_historical_splice,
        )


class CorporateActionReplayRequest(ApiRequestModel):
    """Chronologically plan and execute a batch of corporate action events."""

    events: list[CorporateActionEventInput] = Field(
        min_length=1,
        max_length=MAX_CORPORATE_ACTION_BATCH_SIZE,
    )
    as_of_date: date | None = None
    dry_run: bool = False
    atomic_batch: bool = False
    allow_historical_splice: bool = False

    def to_options(self) -> CorporateActionApplyOptions:
        return CorporateActionApplyOptions(
            dry_run=self.dry_run,
            allow_historical_splice=self.allow_historical_splice,
        )
