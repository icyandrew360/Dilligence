"""Pydantic domain models for reference.instrument_lineage."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import ClassVar
from uuid import UUID

from pydantic import Field, model_validator

from sw.security_master.domain.enums import LineageEventType
from sw.security_master.domain.models.base import (
    AuditTimestampsMixin,
    DomainModel,
    UpdateModel,
)


class InstrumentLineage(AuditTimestampsMixin):
    lineage_id: UUID
    predecessor_instrument_id: UUID
    successor_instrument_id: UUID | None = None
    event_type: LineageEventType
    effective_date: date
    ratio: Decimal | None = None
    notes: str | None = None


class InstrumentLineageCreate(DomainModel):
    predecessor_instrument_id: UUID
    successor_instrument_id: UUID | None = None
    event_type: LineageEventType
    effective_date: date
    ratio: Decimal | None = Field(default=None, ge=Decimal(0))
    notes: str | None = None

    @model_validator(mode="after")
    def _validate_not_self_edge(self) -> InstrumentLineageCreate:
        if (
            self.successor_instrument_id is not None
            and self.predecessor_instrument_id == self.successor_instrument_id
        ):
            raise ValueError(
                "predecessor_instrument_id and successor_instrument_id must be distinct"
            )
        return self


class InstrumentLineageUpdate(UpdateModel):
    _non_nullable_fields: ClassVar[frozenset[str]] = frozenset({"event_type", "effective_date"})

    successor_instrument_id: UUID | None = None
    event_type: LineageEventType | None = None
    effective_date: date | None = None
    ratio: Decimal | None = Field(default=None, ge=Decimal(0))
    notes: str | None = None


class LineageTraversalStep(InstrumentLineage):
    """Single edge step returned by a WITH RECURSIVE lineage CTE traversal."""

    depth: int
    path_edge_ids: tuple[UUID, ...]
    visited_nodes: tuple[UUID, ...]
    cumulative_ratio: Decimal | None = None
    is_cycle: bool = False
