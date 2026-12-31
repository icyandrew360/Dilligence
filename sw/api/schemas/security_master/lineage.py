"""API request schemas for corporate-action instrument lineage edges."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import ClassVar
from uuid import UUID

from pydantic import Field, model_validator

from sw.api.schemas.common import ApiPatchModel, ApiRequestModel
from sw.security_master.domain.enums import LineageEventType
from sw.security_master.domain.models.lineage import (
    InstrumentLineageCreate,
    InstrumentLineageUpdate,
)


class LineageEdgeCreateRequest(ApiRequestModel):
    """Strict POST schema for reference.instrument_lineage."""

    predecessor_instrument_id: UUID
    successor_instrument_id: UUID | None = None
    event_type: LineageEventType
    effective_date: date
    ratio: Decimal | None = Field(default=None, ge=Decimal(0))
    notes: str | None = None

    @model_validator(mode="after")
    def _validate_not_self_edge(self) -> LineageEdgeCreateRequest:
        if (
            self.successor_instrument_id is not None
            and self.predecessor_instrument_id == self.successor_instrument_id
        ):
            raise ValueError(
                "predecessor_instrument_id and successor_instrument_id must be distinct"
            )
        return self

    def to_domain(self) -> InstrumentLineageCreate:
        return InstrumentLineageCreate.model_validate(self.model_dump())


class LineageEdgeUpdateRequest(ApiPatchModel):
    """Strict PATCH schema for reference.instrument_lineage."""

    _non_nullable_fields: ClassVar[frozenset[str]] = frozenset({"event_type", "effective_date"})

    successor_instrument_id: UUID | None = None
    event_type: LineageEventType | None = None
    effective_date: date | None = None
    ratio: Decimal | None = Field(default=None, ge=Decimal(0))
    notes: str | None = None

    def to_domain(self) -> InstrumentLineageUpdate:
        return InstrumentLineageUpdate.model_validate(self.model_dump(exclude_unset=True))
