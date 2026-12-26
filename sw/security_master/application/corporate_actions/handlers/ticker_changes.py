"""Corporate action handlers for single ticker changes and circular ticker swap groups."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any
from uuid import UUID

from sw.security_master.application.corporate_actions.resolvers import (
    lock_issuers,
    resolve_listing,
)
from sw.security_master.domain.enums import (
    AffectedEntityRole,
    AffectedEntityType,
    CorporateActionStatus,
    ListingStatus,
)
from sw.security_master.domain.exceptions import TemporalValidationError
from sw.security_master.domain.models.corporate_action import (
    CorporateActionAffectedEntity,
    CorporateActionApplyOptions,
    CorporateActionOutcome,
    TickerChangeEvent,
)
from sw.security_master.domain.models.instrument import Instrument
from sw.security_master.domain.models.listing import (
    Listing,
    ListingTicker,
    ListingTickerCreate,
    ListingTickerTransition,
)
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork


def _containing_interval(rows: Sequence[Any], target_date: date) -> Any | None:
    return next(
        (
            r
            for r in rows
            if r.valid_from <= target_date and (r.valid_to is None or target_date < r.valid_to)
        ),
        None,
    )


async def apply_ticker_change(
    uow: SecurityMasterUnitOfWork,
    event: TickerChangeEvent,
    options: CorporateActionApplyOptions,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    """Apply a single ticker transition or historical splice on a listing."""
    listing = await resolve_listing(uow, event.listing, event.effective_date)
    inst = await uow.instruments.get_instrument(listing.instrument_id)
    assert inst is not None
    await lock_issuers(uow, {inst.issuer_id})

    listing = await uow.listings.get_listing(listing.listing_id)
    assert listing is not None
    if listing.status == ListingStatus.DELISTED and not options.allow_historical_splice:
        raise TemporalValidationError(
            f"Cannot apply ticker_change to delisted listing {listing.listing_id}"
        )

    all_tickers = await uow.listings.list_tickers(listing.listing_id)
    active = next((t for t in all_tickers if t.valid_to is None), None)
    affected = [
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.LISTING,
            entity_id=listing.listing_id,
            role=AffectedEntityRole.TARGET,
        ),
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.INSTRUMENT,
            entity_id=inst.instrument_id,
            role=AffectedEntityRole.TARGET,
        ),
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.ISSUER,
            entity_id=inst.issuer_id,
            role=AffectedEntityRole.TARGET,
        ),
    ]

    if (
        active is not None
        and active.ticker == event.new_ticker
        and event.effective_date >= active.valid_from
    ):
        return (
            False,
            {
                "listing_id": str(listing.listing_id),
                "exchange": listing.exchange,
                "ticker": active.ticker,
                "noop": True,
            },
            affected,
            None,
        )

    has_later_closed = any(
        t.valid_to is not None and event.effective_date < t.valid_to for t in all_tickers
    )
    is_out_of_order = (
        (active is not None and event.effective_date <= active.valid_from)
        or (active is None and has_later_closed)
        or (
            active is None
            and listing.delisted_date is not None
            and event.effective_date < listing.delisted_date
        )
    )

    transition_data = ListingTickerTransition(
        ticker=event.new_ticker,
        effective_date=event.effective_date,
    )

    if is_out_of_order:
        if not options.allow_historical_splice:
            ref_from = active.valid_from if active is not None else listing.listed_date
            raise TemporalValidationError(
                f"OUT_OF_ORDER_EFFECTIVE_DATE: ticker_change effective_date "
                f"({event.effective_date}) is not after active valid_from ({ref_from}); "
                "pass allow_historical_splice=True for scalar historical backfills",
                error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
            )
        if event.old_ticker is not None:
            containing = _containing_interval(all_tickers, event.effective_date)
            if containing is not None and containing.ticker != event.old_ticker:
                raise TemporalValidationError(
                    f"Expected historical ticker '{event.old_ticker}' on listing "
                    f"{listing.listing_id} as of {event.effective_date}, "
                    f"found '{containing.ticker}'"
                )
        res = await uow.listings.splice_listing_ticker(listing.listing_id, transition_data)
    else:
        if event.old_ticker is not None and active is not None and active.ticker != event.old_ticker:
            raise TemporalValidationError(
                f"Expected active ticker '{event.old_ticker}' on listing {listing.listing_id}, "
                f"found '{active.ticker}'"
            )
        res = await uow.listings.transition_listing_ticker(listing.listing_id, transition_data)

    summary = {
        "listing_id": str(listing.listing_id),
        "exchange": listing.exchange,
        "old_ticker": res.closed.ticker if res.closed else None,
        "new_ticker": res.opened.ticker,
        "spliced": is_out_of_order,
    }
    return res.changed, summary, affected, None


async def apply_ticker_swap_group(
    uow: SecurityMasterUnitOfWork,
    events: Sequence[TickerChangeEvent],
    *,
    options: CorporateActionApplyOptions | None = None,
) -> list[CorporateActionOutcome]:
    """Atomically apply a same-day circular ticker swap cycle via two-phase close-then-open."""
    if not events:
        return []
    opts = options or CorporateActionApplyOptions()
    effective_date = events[0].effective_date
    if any(ev.effective_date != effective_date for ev in events):
        raise TemporalValidationError(
            "All events in a ticker swap group must share the same effective_date"
        )

    resolved: list[tuple[TickerChangeEvent, Listing, Instrument]] = []
    issuer_ids: set[UUID] = set()
    seen_listing_ids: set[UUID] = set()
    for ev in events:
        listing = await resolve_listing(uow, ev.listing, effective_date)
        if listing.listing_id in seen_listing_ids:
            raise TemporalValidationError(
                f"Duplicate listing {listing.listing_id} in same-day ticker swap group"
            )
        seen_listing_ids.add(listing.listing_id)
        if listing.status == ListingStatus.DELISTED and not opts.allow_historical_splice:
            raise TemporalValidationError(
                f"Cannot change ticker on delisted listing {listing.listing_id}"
            )
        inst = await uow.instruments.get_instrument(listing.instrument_id)
        assert inst is not None
        issuer_ids.add(inst.issuer_id)
        resolved.append((ev, listing, inst))

    await lock_issuers(uow, issuer_ids)

    targets_by_listing: dict[UUID, tuple[ListingTicker, date | None, bool]] = {}
    for ev, listing, _ in resolved:
        fresh_lst = await uow.listings.get_listing(listing.listing_id)
        assert fresh_lst is not None
        if fresh_lst.status == ListingStatus.DELISTED and not opts.allow_historical_splice:
            raise TemporalValidationError(
                f"Cannot change ticker on delisted listing {fresh_lst.listing_id}"
            )
        all_tickers = await uow.listings.list_tickers(fresh_lst.listing_id)
        active = next((t for t in all_tickers if t.valid_to is None), None)
        has_later_closed = any(
            t.valid_to is not None and effective_date < t.valid_to for t in all_tickers
        )
        is_out_of_order = (
            (active is not None and effective_date <= active.valid_from)
            or (active is None and has_later_closed)
        )
        if is_out_of_order:
            if not opts.allow_historical_splice:
                ref_from = active.valid_from if active is not None else fresh_lst.listed_date
                raise TemporalValidationError(
                    f"OUT_OF_ORDER_EFFECTIVE_DATE: effective_date ({effective_date}) must be "
                    f"strictly after active ticker valid_from ({ref_from})",
                    error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
                )
            containing = _containing_interval(all_tickers, effective_date)
            if containing is None:
                raise TemporalValidationError(
                    f"No listing_ticker interval contains effective_date ({effective_date}) "
                    f"for listing {fresh_lst.listing_id}"
                )
            if effective_date <= containing.valid_from:
                raise TemporalValidationError(
                    f"OUT_OF_ORDER_EFFECTIVE_DATE: effective_date ({effective_date}) must be "
                    f"strictly after containing valid_from ({containing.valid_from})",
                    error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
                )
            target_row = containing
            target_valid_to = containing.valid_to
            spliced = True
        else:
            if active is None:
                raise TemporalValidationError(
                    f"No active ticker on listing {fresh_lst.listing_id} to swap on {effective_date}"
                )
            target_row = active
            target_valid_to = None
            spliced = False

        if ev.old_ticker is not None and target_row.ticker != ev.old_ticker:
            raise TemporalValidationError(
                f"Expected old_ticker='{ev.old_ticker}' on listing {fresh_lst.listing_id}, "
                f"found '{target_row.ticker}'"
            )
        targets_by_listing[fresh_lst.listing_id] = (target_row, target_valid_to, spliced)

    closed_by_listing: dict[UUID, ListingTicker] = {}
    for _, listing, _ in sorted(resolved, key=lambda item: str(item[1].listing_id)):
        target_row, _, _ = targets_by_listing[listing.listing_id]
        closed_by_listing[listing.listing_id] = await uow.listings.close_listing_ticker_by_id(
            target_row.listing_ticker_id,
            effective_date,
        )

    outcomes: list[CorporateActionOutcome] = []
    for ev, listing, inst in resolved:
        _, target_valid_to, spliced = targets_by_listing[listing.listing_id]
        opened = await uow.listings.add_listing_ticker(
            ListingTickerCreate(
                listing_id=listing.listing_id,
                ticker=ev.new_ticker,
                valid_from=effective_date,
                valid_to=target_valid_to,
            )
        )
        closed = closed_by_listing[listing.listing_id]
        affected = (
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.LISTING,
                entity_id=listing.listing_id,
                role=AffectedEntityRole.TARGET,
            ),
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.INSTRUMENT,
                entity_id=inst.instrument_id,
                role=AffectedEntityRole.TARGET,
            ),
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.ISSUER,
                entity_id=inst.issuer_id,
                role=AffectedEntityRole.TARGET,
            ),
        )
        outcomes.append(
            CorporateActionOutcome(
                source=ev.source,
                external_event_id=ev.resolved_external_event_id(),
                event_fingerprint_sha256=ev.fingerprint_sha256(),
                action_type=ev.action_type,
                effective_date=effective_date,
                status=CorporateActionStatus.APPLIED,
                changed=True,
                dry_run=opts.dry_run,
                summary={
                    "listing_id": str(listing.listing_id),
                    "exchange": listing.exchange,
                    "old_ticker": closed.ticker,
                    "new_ticker": opened.ticker,
                    "swap_group_size": len(resolved),
                    "spliced": spliced,
                },
                affected_entities=affected,
            )
        )
    return outcomes
