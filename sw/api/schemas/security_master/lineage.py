"""API request schemas for corporate-action instrument lineage edges."""

from __future__ import annotations

from pydantic import ConfigDict

from sw.security_master.domain.models.lineage import (
    InstrumentLineageCreate,
    InstrumentLineageUpdate,
)


class LineageEdgeCreateRequest(InstrumentLineageCreate):
    """Strict POST schema for reference.instrument_lineage."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class LineageEdgeUpdateRequest(InstrumentLineageUpdate):
    """Strict PATCH schema for reference.instrument_lineage."""

    model_config = ConfigDict(extra="forbid", frozen=True)
