"""Pure deterministic chronological planner, intra-day phase sorter, and ticker swap detector."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from sw.security_master.domain.enums import CorporateActionType
from sw.security_master.domain.models.corporate_action import (
    ConversionEvent,
    CorporateActionEventInput,
    ExchangeTransferEvent,
    SpinoffEvent,
    TickerChangeEvent,
)

# Intra-day causal execution phases:
#   10: Issuer attribute/name transitions
#   20: Terminations & symbol/identifier releases (delistings, M&A, bankruptcies, full conversions)
#   25: Exchange transfers (frees old venue ticker, claims new venue after Phase 20 releases)
#   30: Non-terminating creations (spin-offs, partial conversions)
#   40: Ticker & identifier transitions (chains topologically ordered, swaps grouped atomically)
#   45: Deferred transfers/spin-offs that claim a ticker freed by a same-day Phase 40 ticker change
#   50: Explicit is_primary and status updates
_PHASE_PRIORITY: dict[CorporateActionType, int] = {
    CorporateActionType.ISSUER_RENAME: 10,
    CorporateActionType.DELISTING: 20,
    CorporateActionType.MERGER: 20,
    CorporateActionType.ACQUISITION: 20,
    CorporateActionType.BANKRUPTCY: 20,
    CorporateActionType.EXCHANGE_TRANSFER: 25,
    CorporateActionType.SPINOFF: 30,
    CorporateActionType.TICKER_CHANGE: 40,
    CorporateActionType.IDENTIFIER_CHANGE: 40,
    CorporateActionType.PRIMARY_UPDATE: 50,
    CorporateActionType.STATUS_UPDATE: 50,
}

_DEFERRED_CLAIM_PHASE = 45


def phase_priority_for_event(event: CorporateActionEventInput) -> int:
    """Return the deterministic intra-day phase priority for an event."""
    if isinstance(event, ConversionEvent):
        return 20 if event.terminates_predecessor else 30
    return _PHASE_PRIORITY[event.action_type]


def _base_sort_key(
    event: CorporateActionEventInput,
    *,
    phase_override: int | None = None,
) -> tuple[date, int, int, str, str]:
    prio = phase_override if phase_override is not None else phase_priority_for_event(event)
    return (
        event.effective_date,
        prio,
        event.sequence_no,
        event.resolved_external_event_id(),
        event.fingerprint_sha256(),
    )


def _ticker_change_venue_and_from_ticker(
    event: TickerChangeEvent,
) -> tuple[str | None, str | None]:
    exchange = event.listing.exchange
    from_ticker = event.old_ticker or event.listing.ticker
    return exchange, from_ticker


def _claimed_venue_tickers(event: CorporateActionEventInput) -> set[tuple[str, str]]:
    """Return statically known (exchange, ticker) pairs newly claimed by a transfer or spinoff."""
    if isinstance(event, ExchangeTransferEvent):
        claimed_ticker = event.new_ticker or event.listing.ticker
        if claimed_ticker is not None:
            return {(event.new_exchange, claimed_ticker)}
    elif isinstance(event, SpinoffEvent) and event.child_spec is not None:
        return {(lst.exchange, lst.ticker) for lst in event.child_spec.listings}
    return set()


@dataclass(frozen=True)
class PlannedUnit:
    """Single executable unit produced by CorporateActionPlanner."""

    kind: Literal["single", "ticker_swap_group"]
    effective_date: date
    phase_priority: int
    events: tuple[CorporateActionEventInput, ...]


def resolve_venue_ticker_graph(
    effective_date: date,
    venue_events_with_from: Sequence[tuple[TickerChangeEvent, str]],
) -> list[PlannedUnit]:
    """Compute SCCs over (from_ticker -> new_ticker) dependencies on one exchange and date.

    Dependency direction:
      If event A claims ticker X (A.new_ticker == X) and event B releases ticker X
      (B.from_ticker == X), then B MUST execute before A (edge B -> A).
    """
    n = len(venue_events_with_from)
    from_ticker_to_idx: dict[str, list[int]] = defaultdict(list)
    for idx, (_, from_t) in enumerate(venue_events_with_from):
        from_ticker_to_idx[from_t].append(idx)

    adj: dict[int, list[int]] = {i: [] for i in range(n)}
    for idx, (ev, _) in enumerate(venue_events_with_from):
        releasers = from_ticker_to_idx.get(ev.new_ticker, ())
        for rel_idx in releasers:
            if rel_idx != idx:
                adj[rel_idx].append(idx)

    # Tarjan's SCC algorithm yields components in reverse topological order.
    index_counter = 0
    indices: dict[int, int] = {}
    lowlink: dict[int, int] = {}
    stack: list[int] = []
    on_stack: set[int] = set()
    sccs_rev_topo: list[list[int]] = []

    def _strongconnect(v: int) -> None:
        nonlocal index_counter
        indices[v] = index_counter
        lowlink[v] = index_counter
        index_counter += 1
        stack.append(v)
        on_stack.add(v)

        for w in adj[v]:
            if w not in indices:
                _strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])

        if lowlink[v] == indices[v]:
            comp: list[int] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            comp.sort()
            sccs_rev_topo.append(comp)

    for i in range(n):
        if i not in indices:
            _strongconnect(i)

    sccs_topo = list(reversed(sccs_rev_topo))
    units: list[PlannedUnit] = []
    for comp in sccs_topo:
        comp_events = tuple(venue_events_with_from[i][0] for i in comp)
        units.append(
            PlannedUnit(
                kind="ticker_swap_group" if len(comp_events) > 1 else "single",
                effective_date=effective_date,
                phase_priority=40,
                events=comp_events,
            )
        )
    return units


class CorporateActionPlanner:
    """Orders corporate action events chronologically with intra-day dependency resolution."""

    def plan(self, events: Sequence[CorporateActionEventInput]) -> list[PlannedUnit]:
        """Return deterministically ordered execution units with ticker chains & swaps resolved."""
        if not events:
            return []

        # Track (exchange, from_ticker) released by Phase 40 ticker changes on each day so
        # same-day ExchangeTransfer / Spinoff events claiming those symbols defer until after Phase 40.
        released_by_day: dict[date, set[tuple[str, str]]] = defaultdict(set)
        for ev in events:
            if isinstance(ev, TickerChangeEvent):
                ex, from_t = _ticker_change_venue_and_from_ticker(ev)
                if ex is not None and from_t is not None and from_t != ev.new_ticker:
                    released_by_day[ev.effective_date].add((ex, from_t))

        annotated: list[tuple[int, CorporateActionEventInput]] = []
        for ev in events:
            prio = phase_priority_for_event(ev)
            if prio in (25, 30):
                claimed = _claimed_venue_tickers(ev)
                if claimed and (claimed & released_by_day.get(ev.effective_date, set())):
                    prio = _DEFERRED_CLAIM_PHASE
            annotated.append((prio, ev))

        annotated.sort(key=lambda item: _base_sort_key(item[1], phase_override=item[0]))

        # Partition by (effective_date, effective_phase) preserving deterministic order.
        buckets: list[tuple[date, int, list[CorporateActionEventInput]]] = []
        for prio, ev in annotated:
            if buckets and buckets[-1][0] == ev.effective_date and buckets[-1][1] == prio:
                buckets[-1][2].append(ev)
            else:
                buckets.append((ev.effective_date, prio, [ev]))

        plan: list[PlannedUnit] = []
        for eff_date, prio, bucket_events in buckets:
            if prio != 40:
                for ev in bucket_events:
                    plan.append(
                        PlannedUnit(
                            kind="single",
                            effective_date=eff_date,
                            phase_priority=prio,
                            events=(ev,),
                        )
                    )
                continue

            ticker_events: list[TickerChangeEvent] = []
            other_phase40: list[CorporateActionEventInput] = []
            for ev in bucket_events:
                if isinstance(ev, TickerChangeEvent):
                    ticker_events.append(ev)
                else:
                    other_phase40.append(ev)

            plan.extend(self._plan_same_day_ticker_changes(eff_date, ticker_events))
            for ev in other_phase40:
                plan.append(
                    PlannedUnit(
                        kind="single",
                        effective_date=eff_date,
                        phase_priority=prio,
                        events=(ev,),
                    )
                )
        return plan

    def _plan_same_day_ticker_changes(
        self,
        effective_date: date,
        events: Sequence[TickerChangeEvent],
    ) -> list[PlannedUnit]:
        """Resolve same-day ticker reuse chains (topological) and circular swaps (grouped)."""
        if not events:
            return []

        by_exchange: dict[str, list[tuple[TickerChangeEvent, str]]] = defaultdict(list)
        unscoped: list[TickerChangeEvent] = []
        for ev in events:
            exchange, from_ticker = _ticker_change_venue_and_from_ticker(ev)
            if exchange is not None and from_ticker is not None and from_ticker != ev.new_ticker:
                by_exchange[exchange].append((ev, from_ticker))
            else:
                unscoped.append(ev)

        units: list[PlannedUnit] = []
        for exchange in sorted(by_exchange.keys()):
            units.extend(resolve_venue_ticker_graph(effective_date, by_exchange[exchange]))

        for ev in unscoped:
            units.append(
                PlannedUnit(
                    kind="single",
                    effective_date=effective_date,
                    phase_priority=40,
                    events=(ev,),
                )
            )
        return units
