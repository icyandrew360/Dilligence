"""Async repository for reference.instrument_lineage (single-hop, CTE-extensible)."""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from sw.security_master.domain.enums import LineageEventType
from sw.security_master.domain.exceptions import InvalidQueryError
from sw.security_master.domain.models.lineage import (
    InstrumentLineage,
    InstrumentLineageCreate,
    InstrumentLineageUpdate,
    LineageTraversalStep,
)
from sw.security_master.persistence.repositories.base import BaseRepository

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

    async def find_natural_edge(
        self,
        predecessor_instrument_id: UUID,
        successor_instrument_id: UUID | None,
        event_type: LineageEventType,
        effective_date: date,
    ) -> InstrumentLineage | None:
        """Find an existing lineage edge matching the natural deduplication key."""
        query = f"""
            SELECT {_LINEAGE_COLUMNS}
            FROM reference.instrument_lineage
            WHERE predecessor_instrument_id = %(predecessor_instrument_id)s
              AND (
                  (%(successor_instrument_id)s::uuid IS NULL AND successor_instrument_id IS NULL)
                  OR successor_instrument_id = %(successor_instrument_id)s::uuid
              )
              AND event_type = %(event_type)s
              AND effective_date = %(effective_date)s
            LIMIT 1
        """
        return await self._fetch_one(
            query,
            {
                "predecessor_instrument_id": predecessor_instrument_id,
                "successor_instrument_id": successor_instrument_id,
                "event_type": event_type,
                "effective_date": effective_date,
            },
            InstrumentLineage,
        )

    async def has_directed_path(
        self,
        source_instrument_id: UUID,
        target_instrument_id: UUID,
    ) -> bool:
        """Return True if any directed lineage path exists from source to target regardless of dates."""
        if source_instrument_id == target_instrument_id:
            return True

        query = """
            WITH RECURSIVE reach(node_id, visited) AS (
                SELECT
                    e.successor_instrument_id,
                    ARRAY[e.predecessor_instrument_id, e.successor_instrument_id]
                FROM reference.instrument_lineage e
                WHERE e.predecessor_instrument_id = %(source_id)s
                  AND e.successor_instrument_id IS NOT NULL

                UNION ALL

                SELECT
                    e.successor_instrument_id,
                    r.visited || e.successor_instrument_id
                FROM reach r
                JOIN reference.instrument_lineage e
                  ON e.predecessor_instrument_id = r.node_id
                WHERE e.successor_instrument_id IS NOT NULL
                  AND NOT (e.successor_instrument_id = ANY(r.visited))
            )
            SELECT EXISTS (
                SELECT 1
                FROM reach
                WHERE node_id = %(target_id)s
            )
        """
        async with self._conn.cursor() as cur:
            await cur.execute(
                query,
                {
                    "source_id": source_instrument_id,
                    "target_id": target_instrument_id,
                },
            )
            row = await cur.fetchone()
            return bool(row and row[0])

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

    async def traverse_forward(
        self,
        instrument_id: UUID,
        *,
        from_date: date | None = None,
        as_of: date | None = None,
        event_types: list[LineageEventType] | tuple[LineageEventType, ...] | None = None,
        max_depth: int = 20,
    ) -> list[LineageTraversalStep]:
        """Recursively walk outgoing lineage edges forward in time with cycle protection.

        Steps up to ``max_depth + 1`` are queried so callers can detect depth truncation
        when any returned row has ``depth > max_depth``.
        """
        if max_depth < 1:
            raise InvalidQueryError("max_depth must be >= 1")
        event_type_values = [str(et) for et in event_types] if event_types is not None else None
        if event_type_values is not None and not event_type_values:
            return []

        query = """
            WITH RECURSIVE lineage_walk AS (
                SELECT
                    e.lineage_id,
                    e.predecessor_instrument_id,
                    e.successor_instrument_id,
                    e.event_type,
                    e.effective_date,
                    e.ratio,
                    e.notes,
                    e.created_at,
                    e.updated_at,
                    1 AS depth,
                    ARRAY[e.lineage_id] AS path_edge_ids,
                    ARRAY[e.predecessor_instrument_id] AS visited_nodes,
                    e.ratio AS cumulative_ratio,
                    FALSE AS is_cycle
                FROM reference.instrument_lineage e
                WHERE e.predecessor_instrument_id = %(instrument_id)s
                  AND (%(from_date)s::date IS NULL OR e.effective_date >= %(from_date)s::date)
                  AND (%(as_of)s::date IS NULL OR e.effective_date <= %(as_of)s::date)
                  AND (
                      %(event_types)s::text[] IS NULL
                      OR e.event_type = ANY(%(event_types)s::text[])
                  )

                UNION ALL

                SELECT
                    e.lineage_id,
                    e.predecessor_instrument_id,
                    e.successor_instrument_id,
                    e.event_type,
                    e.effective_date,
                    e.ratio,
                    e.notes,
                    e.created_at,
                    e.updated_at,
                    w.depth + 1 AS depth,
                    w.path_edge_ids || e.lineage_id AS path_edge_ids,
                    w.visited_nodes || w.successor_instrument_id AS visited_nodes,
                    CASE
                        WHEN w.cumulative_ratio IS NULL OR e.ratio IS NULL THEN NULL
                        ELSE w.cumulative_ratio * e.ratio
                    END AS cumulative_ratio,
                    (
                        e.successor_instrument_id IS NOT NULL
                        AND e.successor_instrument_id = ANY(
                            w.visited_nodes || w.successor_instrument_id
                        )
                    ) AS is_cycle
                FROM lineage_walk w
                JOIN reference.instrument_lineage e
                  ON e.predecessor_instrument_id = w.successor_instrument_id
                WHERE w.successor_instrument_id IS NOT NULL
                  AND NOT w.is_cycle
                  AND w.depth <= %(max_depth)s
                  AND e.effective_date >= w.effective_date
                  AND (%(as_of)s::date IS NULL OR e.effective_date <= %(as_of)s::date)
                  AND (
                      %(event_types)s::text[] IS NULL
                      OR e.event_type = ANY(%(event_types)s::text[])
                  )
            )
            SELECT
                lineage_id,
                predecessor_instrument_id,
                successor_instrument_id,
                event_type,
                effective_date,
                ratio,
                notes,
                created_at,
                updated_at,
                depth,
                path_edge_ids,
                visited_nodes,
                cumulative_ratio,
                is_cycle
            FROM lineage_walk
            ORDER BY depth ASC, effective_date ASC, lineage_id ASC
        """
        return await self._fetch_all(
            query,
            {
                "instrument_id": instrument_id,
                "from_date": from_date,
                "as_of": as_of,
                "event_types": event_type_values,
                "max_depth": max_depth,
            },
            LineageTraversalStep,
        )

    async def traverse_backward(
        self,
        instrument_id: UUID,
        *,
        from_date: date | None = None,
        as_of: date | None = None,
        event_types: list[LineageEventType] | tuple[LineageEventType, ...] | None = None,
        max_depth: int = 20,
    ) -> list[LineageTraversalStep]:
        """Recursively walk incoming lineage edges backward in time with cycle protection.

        Steps up to ``max_depth + 1`` are queried so callers can detect depth truncation
        when any returned row has ``depth > max_depth``.
        """
        if max_depth < 1:
            raise InvalidQueryError("max_depth must be >= 1")
        event_type_values = [str(et) for et in event_types] if event_types is not None else None
        if event_type_values is not None and not event_type_values:
            return []

        query = """
            WITH RECURSIVE lineage_walk AS (
                SELECT
                    e.lineage_id,
                    e.predecessor_instrument_id,
                    e.successor_instrument_id,
                    e.event_type,
                    e.effective_date,
                    e.ratio,
                    e.notes,
                    e.created_at,
                    e.updated_at,
                    1 AS depth,
                    ARRAY[e.lineage_id] AS path_edge_ids,
                    ARRAY[e.successor_instrument_id] AS visited_nodes,
                    e.ratio AS cumulative_ratio,
                    FALSE AS is_cycle
                FROM reference.instrument_lineage e
                WHERE e.successor_instrument_id = %(instrument_id)s
                  AND (%(from_date)s::date IS NULL OR e.effective_date >= %(from_date)s::date)
                  AND (%(as_of)s::date IS NULL OR e.effective_date <= %(as_of)s::date)
                  AND (
                      %(event_types)s::text[] IS NULL
                      OR e.event_type = ANY(%(event_types)s::text[])
                  )

                UNION ALL

                SELECT
                    e.lineage_id,
                    e.predecessor_instrument_id,
                    e.successor_instrument_id,
                    e.event_type,
                    e.effective_date,
                    e.ratio,
                    e.notes,
                    e.created_at,
                    e.updated_at,
                    w.depth + 1 AS depth,
                    w.path_edge_ids || e.lineage_id AS path_edge_ids,
                    w.visited_nodes || w.predecessor_instrument_id AS visited_nodes,
                    CASE
                        WHEN w.cumulative_ratio IS NULL OR e.ratio IS NULL THEN NULL
                        ELSE w.cumulative_ratio * e.ratio
                    END AS cumulative_ratio,
                    (
                        e.predecessor_instrument_id = ANY(
                            w.visited_nodes || w.predecessor_instrument_id
                        )
                    ) AS is_cycle
                FROM lineage_walk w
                JOIN reference.instrument_lineage e
                  ON e.successor_instrument_id = w.predecessor_instrument_id
                WHERE NOT w.is_cycle
                  AND w.depth <= %(max_depth)s
                  AND e.effective_date <= w.effective_date
                  AND (%(from_date)s::date IS NULL OR e.effective_date >= %(from_date)s::date)
                  AND (%(as_of)s::date IS NULL OR e.effective_date <= %(as_of)s::date)
                  AND (
                      %(event_types)s::text[] IS NULL
                      OR e.event_type = ANY(%(event_types)s::text[])
                  )
            )
            SELECT
                lineage_id,
                predecessor_instrument_id,
                successor_instrument_id,
                event_type,
                effective_date,
                ratio,
                notes,
                created_at,
                updated_at,
                depth,
                path_edge_ids,
                visited_nodes,
                cumulative_ratio,
                is_cycle
            FROM lineage_walk
            ORDER BY depth ASC, effective_date DESC, lineage_id ASC
        """
        return await self._fetch_all(
            query,
            {
                "instrument_id": instrument_id,
                "from_date": from_date,
                "as_of": as_of,
                "event_types": event_type_values,
                "max_depth": max_depth,
            },
            LineageTraversalStep,
        )
