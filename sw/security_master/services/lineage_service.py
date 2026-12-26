"""Corporate-action lineage traversal and economic position resolution service."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection

from sw.security_master.domain.enums import LineageDirection, LineageEventType
from sw.security_master.domain.exceptions import EntityNotFoundError, InvalidQueryError
from sw.security_master.domain.models.instrument import Instrument
from sw.security_master.domain.models.lineage import InstrumentLineage, LineageTraversalStep
from sw.security_master.persistence.repositories.instrument import InstrumentRepository
from sw.security_master.persistence.repositories.lineage import LineageRepository
from sw.security_master.services._base import BaseReadService
from sw.security_master.services.models import (
    EffectiveInstrumentOutcome,
    LineageGraph,
    LineagePath,
)

_NON_SPINOFF_EVENT_TYPES = tuple(
    et for et in LineageEventType if et != LineageEventType.SPINOFF
)

_INSTRUMENT_COLUMNS = (
    "instrument_id, issuer_id, security_type, share_class, share_class_figi, "
    "is_primary, status, created_at, updated_at"
)


def _step_to_edge(step: LineageTraversalStep) -> InstrumentLineage:
    return InstrumentLineage(
        lineage_id=step.lineage_id,
        predecessor_instrument_id=step.predecessor_instrument_id,
        successor_instrument_id=step.successor_instrument_id,
        event_type=step.event_type,
        effective_date=step.effective_date,
        ratio=step.ratio,
        notes=step.notes,
        created_at=step.created_at,
        updated_at=step.updated_at,
    )


def _multiply_ratio(current: Decimal | None, edge_ratio: Decimal | None) -> Decimal | None:
    if current is None or edge_ratio is None:
        return None
    return current * edge_ratio


def _validate_date_bounds(from_date: date | None, as_of_date: date | None) -> None:
    if from_date is not None and as_of_date is not None and from_date > as_of_date:
        raise InvalidQueryError(
            f"from_date ({from_date}) cannot be after as_of_date ({as_of_date})"
        )


class LineageService(BaseReadService):
    """Traverse reference.instrument_lineage across M&A chains, spin-offs, and bankruptcies."""

    async def traverse(
        self,
        instrument_id: UUID,
        *,
        direction: LineageDirection = LineageDirection.FORWARD,
        as_of_date: date | None = None,
        from_date: date | None = None,
        event_types: Sequence[LineageEventType] | None = None,
        max_depth: int = 20,
    ) -> LineageGraph:
        """Return the deduplicated lineage subgraph reachable from ``instrument_id``."""
        _validate_date_bounds(from_date, as_of_date)
        event_type_tuple = tuple(event_types) if event_types is not None else None

        async with self._connection(repeatable_read=True) as conn:
            root = await InstrumentRepository(conn).get_instrument(instrument_id)
            if root is None:
                raise EntityNotFoundError(f"Instrument {instrument_id} not found")

            lineage_repo = LineageRepository(conn)
            steps: list[LineageTraversalStep] = []
            if direction in (LineageDirection.FORWARD, LineageDirection.BOTH):
                steps.extend(
                    await lineage_repo.traverse_forward(
                        instrument_id,
                        from_date=from_date,
                        as_of=as_of_date,
                        event_types=event_type_tuple,
                        max_depth=max_depth,
                    )
                )
            if direction in (LineageDirection.BACKWARD, LineageDirection.BOTH):
                steps.extend(
                    await lineage_repo.traverse_backward(
                        instrument_id,
                        from_date=from_date,
                        as_of=as_of_date,
                        event_types=event_type_tuple,
                        max_depth=max_depth,
                    )
                )

            cycle_detected = any(step.is_cycle for step in steps)
            truncated = any(step.depth > max_depth and not step.is_cycle for step in steps)

            edges_by_id: dict[UUID, InstrumentLineage] = {}
            for step in steps:
                if step.is_cycle or step.depth > max_depth:
                    continue
                if step.lineage_id not in edges_by_id:
                    edges_by_id[step.lineage_id] = _step_to_edge(step)

            sorted_edges = tuple(
                sorted(
                    edges_by_id.values(),
                    key=lambda e: (e.effective_date, str(e.lineage_id)),
                )
            )

            node_ids: set[UUID] = {instrument_id}
            for edge in sorted_edges:
                node_ids.add(edge.predecessor_instrument_id)
                if edge.successor_instrument_id is not None:
                    node_ids.add(edge.successor_instrument_id)

            nodes = await self._fetch_instruments_by_ids(conn, node_ids)
            return LineageGraph(
                root_instrument_id=instrument_id,
                direction=direction,
                as_of_date=as_of_date,
                from_date=from_date,
                nodes=nodes,
                edges=sorted_edges,
                truncated=truncated,
                cycle_detected=cycle_detected,
            )

    async def get_lineage_paths(
        self,
        instrument_id: UUID,
        *,
        direction: LineageDirection = LineageDirection.FORWARD,
        as_of_date: date | None = None,
        from_date: date | None = None,
        event_types: Sequence[LineageEventType] | None = None,
        max_depth: int = 20,
    ) -> list[LineagePath]:
        """Return maximal ordered corporate-action edge paths from ``instrument_id``.

        Edges in each returned path follow the traversal direction (for ``FORWARD``,
        earliest-to-latest starting at ``instrument_id``; for ``BACKWARD``, latest-to-earliest
        stepping back from ``instrument_id`` to each earliest predecessor).
        """
        if direction == LineageDirection.BOTH:
            raise InvalidQueryError(
                "get_lineage_paths requires direction=FORWARD or direction=BACKWARD"
            )
        _validate_date_bounds(from_date, as_of_date)
        event_type_tuple = tuple(event_types) if event_types is not None else None

        async with self._connection(repeatable_read=True) as conn:
            root = await InstrumentRepository(conn).get_instrument(instrument_id)
            if root is None:
                raise EntityNotFoundError(f"Instrument {instrument_id} not found")

            lineage_repo = LineageRepository(conn)
            if direction == LineageDirection.FORWARD:
                steps = await lineage_repo.traverse_forward(
                    instrument_id,
                    from_date=from_date,
                    as_of=as_of_date,
                    event_types=event_type_tuple,
                    max_depth=max_depth,
                )
            else:
                steps = await lineage_repo.traverse_backward(
                    instrument_id,
                    from_date=from_date,
                    as_of=as_of_date,
                    event_types=event_type_tuple,
                    max_depth=max_depth,
                )

        valid_steps = [
            step for step in steps if not step.is_cycle and step.depth <= max_depth
        ]
        if not valid_steps:
            return []

        edges_by_id: dict[UUID, InstrumentLineage] = {
            step.lineage_id: _step_to_edge(step) for step in valid_steps
        }
        strict_prefixes: set[tuple[UUID, ...]] = set()
        for step in valid_steps:
            if len(step.path_edge_ids) > 1:
                strict_prefixes.add(step.path_edge_ids[:-1])

        paths: list[LineagePath] = []
        for step in valid_steps:
            if step.path_edge_ids in strict_prefixes:
                continue
            path_edges = tuple(edges_by_id[eid] for eid in step.path_edge_ids)
            if direction == LineageDirection.FORWARD:
                terminal_id = step.successor_instrument_id
                is_liquidated = terminal_id is None
            else:
                terminal_id = step.predecessor_instrument_id
                is_liquidated = False

            paths.append(
                LineagePath(
                    root_instrument_id=instrument_id,
                    direction=direction,
                    edges=path_edges,
                    terminal_instrument_id=terminal_id,
                    cumulative_ratio=step.cumulative_ratio,
                    is_liquidated=is_liquidated,
                )
            )
        return paths

    async def resolve_effective_instruments(
        self,
        instrument_id: UUID,
        *,
        as_of_date: date,
        from_date: date | None = None,
        include_spinoffs: bool = True,
        max_depth: int = 20,
    ) -> list[EffectiveInstrumentOutcome]:
        """Map an instrument held on ``from_date`` forward to its effective holding(s) on ``as_of_date``.

        Spin-offs are treated as non-terminating for the parent instrument: the parent remains
        active with ratio 1 alongside each spun-off child (unless the parent subsequently
        undergoes a terminating merger, acquisition, conversion, or bankruptcy).
        """
        _validate_date_bounds(from_date, as_of_date)
        event_filter = None if include_spinoffs else _NON_SPINOFF_EVENT_TYPES

        async with self._connection(repeatable_read=True) as conn:
            root = await InstrumentRepository(conn).get_instrument(instrument_id)
            if root is None:
                raise EntityNotFoundError(f"Instrument {instrument_id} not found")

            steps = await LineageRepository(conn).traverse_forward(
                instrument_id,
                from_date=from_date,
                as_of=as_of_date,
                event_types=event_filter,
                max_depth=max_depth,
            )

        edges_by_id: dict[UUID, InstrumentLineage] = {}
        for step in steps:
            if step.is_cycle or step.depth > max_depth:
                continue
            if step.lineage_id not in edges_by_id:
                edges_by_id[step.lineage_id] = _step_to_edge(step)

        adj: dict[UUID, list[InstrumentLineage]] = defaultdict(list)
        for edge in edges_by_id.values():
            adj[edge.predecessor_instrument_id].append(edge)
        for pred_edges in adj.values():
            pred_edges.sort(key=lambda e: (e.effective_date, str(e.lineage_id)))

        outcomes: list[EffectiveInstrumentOutcome] = []

        def _walk(
            node_id: UUID,
            min_date: date | None,
            ratio: Decimal | None,
            path: tuple[InstrumentLineage, ...],
            visited: frozenset[UUID],
            depth: int,
        ) -> None:
            eligible = [
                e
                for e in adj.get(node_id, ())
                if (min_date is None or e.effective_date >= min_date)
                and e.effective_date <= as_of_date
                and (include_spinoffs or e.event_type != LineageEventType.SPINOFF)
            ]
            terminating = [e for e in eligible if e.event_type != LineageEventType.SPINOFF]
            earliest_term_date = (
                min(e.effective_date for e in terminating) if terminating else None
            )
            active_terminating = [
                e for e in terminating if e.effective_date == earliest_term_date
            ]
            spinoffs = [
                e
                for e in eligible
                if e.event_type == LineageEventType.SPINOFF
                and (earliest_term_date is None or e.effective_date <= earliest_term_date)
            ]

            if not active_terminating:
                outcomes.append(
                    EffectiveInstrumentOutcome(
                        instrument_id=node_id,
                        cumulative_ratio=ratio,
                        is_liquidated=False,
                        terminal_event=path[-1] if path else None,
                        path=path,
                    )
                )
            else:
                advanced_any = False
                for edge in active_terminating:
                    next_ratio = _multiply_ratio(ratio, edge.ratio)
                    next_path = (*path, edge)
                    succ_id = edge.successor_instrument_id
                    if succ_id is None:
                        advanced_any = True
                        outcomes.append(
                            EffectiveInstrumentOutcome(
                                instrument_id=None,
                                cumulative_ratio=next_ratio,
                                is_liquidated=True,
                                terminal_event=edge,
                                path=next_path,
                            )
                        )
                    elif succ_id in visited:
                        continue
                    elif depth + 1 >= max_depth:
                        advanced_any = True
                        outcomes.append(
                            EffectiveInstrumentOutcome(
                                instrument_id=succ_id,
                                cumulative_ratio=next_ratio,
                                is_liquidated=False,
                                terminal_event=edge,
                                path=next_path,
                            )
                        )
                    else:
                        advanced_any = True
                        _walk(
                            succ_id,
                            edge.effective_date,
                            next_ratio,
                            next_path,
                            visited | {succ_id},
                            depth + 1,
                        )
                if not advanced_any:
                    # All terminating edges closed a cycle; preserve current instrument cleanly.
                    outcomes.append(
                        EffectiveInstrumentOutcome(
                            instrument_id=node_id,
                            cumulative_ratio=ratio,
                            is_liquidated=False,
                            terminal_event=path[-1] if path else None,
                            path=path,
                        )
                    )

            for edge in spinoffs:
                next_ratio = _multiply_ratio(ratio, edge.ratio)
                next_path = (*path, edge)
                succ_id = edge.successor_instrument_id
                if succ_id is None:
                    outcomes.append(
                        EffectiveInstrumentOutcome(
                            instrument_id=None,
                            cumulative_ratio=next_ratio,
                            is_liquidated=True,
                            terminal_event=edge,
                            path=next_path,
                        )
                    )
                elif succ_id in visited:
                    continue
                elif depth + 1 >= max_depth:
                    outcomes.append(
                        EffectiveInstrumentOutcome(
                            instrument_id=succ_id,
                            cumulative_ratio=next_ratio,
                            is_liquidated=False,
                            terminal_event=edge,
                            path=next_path,
                        )
                    )
                else:
                    _walk(
                        succ_id,
                        edge.effective_date,
                        next_ratio,
                        next_path,
                        visited | {succ_id},
                        depth + 1,
                    )

        _walk(
            instrument_id,
            from_date,
            Decimal(1),
            (),
            frozenset({instrument_id}),
            0,
        )
        return outcomes

    async def _fetch_instruments_by_ids(
        self,
        conn: AsyncConnection[Any],
        instrument_ids: set[UUID],
    ) -> dict[UUID, Instrument]:
        if not instrument_ids:
            return {}
        query = f"""
            SELECT {_INSTRUMENT_COLUMNS}
            FROM reference.instrument
            WHERE instrument_id = ANY(%(ids)s::uuid[])
        """
        rows = await self._fetch_all(
            conn,
            query,
            {"ids": list(instrument_ids)},
            Instrument,
        )
        return {row.instrument_id: row for row in rows}
