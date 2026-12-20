"""Async repository for reference.instrument_lineage (single-hop, CTE-extensible)."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from sw.security_master.domain.models.lineage import (
    InstrumentLineage,
    InstrumentLineageCreate,
    InstrumentLineageUpdate,
)
from sw.security_master.domain.repositories.base import BaseRepository

# Shared projection reused by single-hop queries and future WITH RECURSIVE CTE chain lookups.
_LINEAGE_COLUMNS = (
    "lineage_id, predecessor_instrument_id, successor_instrument_id, "
    "event_type, effective_date, ratio, notes, created_at, updated_at"
)
_LINEAGE_UPDATE_COLUMNS = frozenset(
    {"successor_instrument_id", "event_type", "effective_date", "ratio", "notes"}
)


class LineageRepository(BaseRepository):
    """Single-hop corporate-action lineage repository designed for additive CTE expansion."""

    async def create_lineage_edge(self, data: InstrumentLineageCreate) -> InstrumentLineage:
        query = f"""
            INSERT INTO reference.instrument_lineage (
                predecessor_instrument_id, successor_instrument_id,
                event_type, effective_date, ratio, notes
            )
            VALUES (
                %(predecessor_instrument_id)s, %(successor_instrument_id)s,
                %(event_type)s, %(effective_date)s, %(ratio)s, %(notes)s
            )
            RETURNING {_LINEAGE_COLUMNS}
        """
        row = await self._fetch_one(
            query,
            {
                "predecessor_instrument_id": data.predecessor_instrument_id,
                "successor_instrument_id": data.successor_instrument_id,
                "event_type": data.event_type,
                "effective_date": data.effective_date,
                "ratio": data.ratio,
                "notes": data.notes,
            },
            InstrumentLineage,
        )
        assert row is not None
        return row

    async def get_lineage_edge(self, lineage_id: UUID) -> InstrumentLineage | None:
        query = f"""
            SELECT {_LINEAGE_COLUMNS}
            FROM reference.instrument_lineage
            WHERE lineage_id = %(lineage_id)s
        """
        return await self._fetch_one(query, {"lineage_id": lineage_id}, InstrumentLineage)

    async def update_lineage_edge(
        self,
        lineage_id: UUID,
        data: InstrumentLineageUpdate,
    ) -> InstrumentLineage:
        return await self._patch_by_pk(
            table="instrument_lineage",
            pk_column="lineage_id",
            pk_value=lineage_id,
            columns_sql=_LINEAGE_COLUMNS,
            payload=data,
            allowed_columns=_LINEAGE_UPDATE_COLUMNS,
            model_cls=InstrumentLineage,
            entity_label="InstrumentLineage",
        )

    async def list_successors(
        self,
        predecessor_instrument_id: UUID,
        *,
        as_of: date | None = None,
    ) -> list[InstrumentLineage]:
        """List direct outgoing lineage edges from predecessor_instrument_id."""
        params: dict[str, Any] = {"predecessor_instrument_id": predecessor_instrument_id}
        if as_of is not None:
            params["as_of"] = as_of
            query = f"""
                SELECT {_LINEAGE_COLUMNS}
                FROM reference.instrument_lineage
                WHERE predecessor_instrument_id = %(predecessor_instrument_id)s
                  AND effective_date <= %(as_of)s
                ORDER BY effective_date ASC, lineage_id ASC
            """
        else:
            query = f"""
                SELECT {_LINEAGE_COLUMNS}
                FROM reference.instrument_lineage
                WHERE predecessor_instrument_id = %(predecessor_instrument_id)s
                ORDER BY effective_date ASC, lineage_id ASC
            """
        return await self._fetch_all(query, params, InstrumentLineage)

    async def list_predecessors(
        self,
        successor_instrument_id: UUID,
        *,
        as_of: date | None = None,
    ) -> list[InstrumentLineage]:
        """List direct incoming lineage edges into successor_instrument_id."""
        params: dict[str, Any] = {"successor_instrument_id": successor_instrument_id}
        if as_of is not None:
            params["as_of"] = as_of
            query = f"""
                SELECT {_LINEAGE_COLUMNS}
                FROM reference.instrument_lineage
                WHERE successor_instrument_id = %(successor_instrument_id)s
                  AND effective_date <= %(as_of)s
                ORDER BY effective_date DESC, lineage_id ASC
            """
        else:
            query = f"""
                SELECT {_LINEAGE_COLUMNS}
                FROM reference.instrument_lineage
                WHERE successor_instrument_id = %(successor_instrument_id)s
                ORDER BY effective_date DESC, lineage_id ASC
            """
        return await self._fetch_all(query, params, InstrumentLineage)
