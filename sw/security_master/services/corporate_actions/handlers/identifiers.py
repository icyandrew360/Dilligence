"""Corporate action handlers for ticker changes, circular ticker swaps, and identifier changes."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any
from uuid import UUID

from sw.security_master.domain.enums import (
    AffectedEntityRole,
    AffectedEntityType,
    CorporateActionStatus,
    ListingStatus,
    SecurityIdentifierType,
)
from sw.security_master.domain.exceptions import (
    DomainConstraintError,
    EntityNotFoundError,
    TemporalValidationError,
)
from sw.security_master.domain.models.corporate_action import (
    CorporateActionAffectedEntity,
    CorporateActionApplyOptions,
    CorporateActionOutcome,
    IdentifierChangeEvent,
    TickerChangeEvent,
)
from sw.security_master.domain.models.identifier import (
    ListingIdentifierCreate,
    ListingIdentifierTransition,
    SecurityIdentifierCreate,
    SecurityIdentifierTransition,
)
from sw.security_master.domain.models.instrument import Instrument
from sw.security_master.domain.models.listing import (
    Listing,
    ListingTicker,
    ListingTickerCreate,
    ListingTickerTransition,
)
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services.corporate_actions.resolvers import (
    lock_issuers,
    resolve_instrument,
    resolve_listing,
)


def _match_active_security_identifier(
    active_rows: Sequence[Any],
    *,
    identifier_type: SecurityIdentifierType,
    previous_value: str | None,
    previous_identifier_id: UUID | None,
) -> Any | None:
    if previous_identifier_id is not None:
        return next((r for r in active_rows if r.identifier_id == previous_identifier_id), None)
    if previous_value is not None:
        return next((r for r in active_rows if r.identifier_value == previous_value), None)
    if identifier_type == SecurityIdentifierType.FIGI_COMPOSITE and len(active_rows) > 1:
        return None
    return active_rows[0] if active_rows else None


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

    # Validate target ticker intervals under lock before mutating any row.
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

    # Phase 1: close/truncate every old ticker in deterministic listing_id order.
    closed_by_listing: dict[UUID, ListingTicker] = {}
    for _, listing, _ in sorted(resolved, key=lambda item: str(item[1].listing_id)):
        target_row, _, _ = targets_by_listing[listing.listing_id]
        closed_by_listing[listing.listing_id] = await uow.listings.close_listing_ticker_by_id(
            target_row.listing_ticker_id,
            effective_date,
        )

    # Phase 2: open every replacement ticker on effective_date.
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


async def apply_identifier_change(
    uow: SecurityMasterUnitOfWork,
    event: IdentifierChangeEvent,
    options: CorporateActionApplyOptions,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    """Apply security-level and/or listing-level identifier transitions, additions, or closures."""
    inst: Instrument | None = None
    listing: Listing | None = None
    issuer_ids: set[UUID] = set()

    if event.instrument is not None:
        inst = await resolve_instrument(uow, event.instrument, event.effective_date)
        issuer_ids.add(inst.issuer_id)
    if event.listing is not None:
        listing = await resolve_listing(uow, event.listing, event.effective_date)
        lst_inst = await uow.instruments.get_instrument(listing.instrument_id)
        assert lst_inst is not None
        if inst is not None and listing.instrument_id != inst.instrument_id:
            raise DomainConstraintError(
                f"Listing {listing.listing_id} belongs to instrument {listing.instrument_id}, "
                f"not requested instrument {inst.instrument_id}"
            )
        issuer_ids.add(lst_inst.issuer_id)
        if inst is None:
            inst = lst_inst

    await lock_issuers(uow, issuer_ids)

    any_changed = False
    affected: list[CorporateActionAffectedEntity] = []
    sec_changes: list[dict[str, Any]] = []
    lst_changes: list[dict[str, Any]] = []

    if inst is not None:
        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.INSTRUMENT,
                entity_id=inst.instrument_id,
                role=AffectedEntityRole.TARGET,
            )
        )
        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.ISSUER,
                entity_id=inst.issuer_id,
                role=AffectedEntityRole.TARGET,
            )
        )

    if inst is not None and event.security_identifiers:
        for item in event.security_identifiers:
            if item.mode == "close":
                if item.previous_identifier_id is not None:
                    existing_typed = await uow.security_identifiers.list_security_identifiers(
                        inst.instrument_id,
                        identifier_type=item.identifier_type,
                    )
                    matched = next(
                        (
                            r
                            for r in existing_typed
                            if r.identifier_id == item.previous_identifier_id
                        ),
                        None,
                    )
                    if matched is None:
                        raise EntityNotFoundError(
                            f"SecurityIdentifier {item.previous_identifier_id} "
                            f"({item.identifier_type}) not found for instrument {inst.instrument_id}"
                        )
                    closed = await uow.security_identifiers.close_security_identifier(
                        item.previous_identifier_id,
                        event.effective_date,
                    )
                else:
                    closed = await uow.security_identifiers.close_active_security_identifier(
                        inst.instrument_id,
                        item.identifier_type,
                        event.effective_date,
                        identifier_value=item.previous_value,
                    )
                any_changed = True
                sec_changes.append(
                    {
                        "identifier_type": str(item.identifier_type),
                        "mode": "close",
                        "closed_value": closed.identifier_value,
                    }
                )
            elif item.mode == "add":
                assert item.new_value is not None
                existing = await uow.security_identifiers.list_security_identifiers(
                    inst.instrument_id,
                    identifier_type=item.identifier_type,
                )
                already = next(
                    (
                        r
                        for r in existing
                        if r.identifier_value == item.new_value and r.valid_to is None
                    ),
                    None,
                )
                if already is not None:
                    sec_changes.append(
                        {
                            "identifier_type": str(item.identifier_type),
                            "mode": "add",
                            "new_value": already.identifier_value,
                            "noop": True,
                        }
                    )
                else:
                    opened = await uow.security_identifiers.add_security_identifier(
                        SecurityIdentifierCreate(
                            instrument_id=inst.instrument_id,
                            identifier_type=item.identifier_type,
                            identifier_value=item.new_value,
                            valid_from=event.effective_date,
                        )
                    )
                    any_changed = True
                    sec_changes.append(
                        {
                            "identifier_type": str(item.identifier_type),
                            "mode": "add",
                            "new_value": opened.identifier_value,
                        }
                    )
            else:
                assert item.new_value is not None
                existing = await uow.security_identifiers.list_security_identifiers(
                    inst.instrument_id,
                    identifier_type=item.identifier_type,
                )
                active_rows = [r for r in existing if r.valid_to is None]

                # Handle multi-active FIGI_COMPOSITE explicitly before out-of-order detection
                if (
                    item.identifier_type == SecurityIdentifierType.FIGI_COMPOSITE
                    and len(active_rows) > 1
                    and item.previous_value is None
                    and item.previous_identifier_id is None
                ):
                    already_figi = next(
                        (
                            r
                            for r in active_rows
                            if r.identifier_value == item.new_value
                            and event.effective_date >= r.valid_from
                        ),
                        None,
                    )
                    if already_figi is not None:
                        sec_changes.append(
                            {
                                "identifier_type": str(item.identifier_type),
                                "mode": "transition",
                                "new_value": already_figi.identifier_value,
                                "noop": True,
                            }
                        )
                        continue
                    raise TemporalValidationError(
                        f"Multiple active FIGI_COMPOSITE identifiers exist for instrument "
                        f"{inst.instrument_id}; specify previous_identifier_id or previous_value"
                    )

                target_active = _match_active_security_identifier(
                    active_rows,
                    identifier_type=item.identifier_type,
                    previous_value=item.previous_value,
                    previous_identifier_id=item.previous_identifier_id,
                )
                if (
                    target_active is not None
                    and target_active.identifier_value == item.new_value
                    and event.effective_date >= target_active.valid_from
                ):
                    sec_changes.append(
                        {
                            "identifier_type": str(item.identifier_type),
                            "mode": "transition",
                            "new_value": target_active.identifier_value,
                            "noop": True,
                        }
                    )
                    continue

                trans = SecurityIdentifierTransition(
                    identifier_type=item.identifier_type,
                    identifier_value=item.new_value,
                    effective_date=event.effective_date,
                    previous_value=item.previous_value,
                    previous_identifier_id=item.previous_identifier_id,
                )
                has_later_closed = any(
                    r.valid_to is not None and event.effective_date < r.valid_to
                    for r in existing
                )
                is_out_of_order = (
                    (target_active is not None and event.effective_date <= target_active.valid_from)
                    or (target_active is None and has_later_closed)
                )
                if is_out_of_order:
                    if not options.allow_historical_splice:
                        raise TemporalValidationError(
                            f"OUT_OF_ORDER_EFFECTIVE_DATE: {item.identifier_type} change "
                            f"effective_date ({event.effective_date}) precedes active interval; "
                            "pass allow_historical_splice=True for scalar historical backfills",
                            error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
                        )
                    res = await uow.security_identifiers.splice_security_identifier(
                        inst.instrument_id, trans
                    )
                else:
                    res = await uow.security_identifiers.transition_security_identifier(
                        inst.instrument_id, trans
                    )
                if res.changed:
                    any_changed = True
                sec_changes.append(
                    {
                        "identifier_type": str(item.identifier_type),
                        "mode": "transition",
                        "old_value": res.closed.identifier_value if res.closed else None,
                        "new_value": res.opened.identifier_value,
                        "spliced": is_out_of_order,
                    }
                )

    if listing is not None and event.listing_identifiers:
        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.LISTING,
                entity_id=listing.listing_id,
                role=AffectedEntityRole.TARGET,
            )
        )
        for item in event.listing_identifiers:
            if item.mode == "close":
                closed = await uow.listing_identifiers.close_active_listing_identifier(
                    listing.listing_id,
                    item.identifier_type,
                    event.effective_date,
                )
                any_changed = True
                lst_changes.append(
                    {
                        "identifier_type": str(item.identifier_type),
                        "mode": "close",
                        "closed_value": closed.identifier_value,
                    }
                )
            elif item.mode == "add":
                assert item.new_value is not None
                existing = await uow.listing_identifiers.list_listing_identifiers(
                    listing.listing_id,
                    identifier_type=item.identifier_type,
                )
                already = next(
                    (
                        r
                        for r in existing
                        if r.identifier_value == item.new_value and r.valid_to is None
                    ),
                    None,
                )
                if already is not None:
                    lst_changes.append(
                        {
                            "identifier_type": str(item.identifier_type),
                            "mode": "add",
                            "new_value": already.identifier_value,
                            "noop": True,
                        }
                    )
                else:
                    opened = await uow.listing_identifiers.add_listing_identifier(
                        ListingIdentifierCreate(
                            listing_id=listing.listing_id,
                            identifier_type=item.identifier_type,
                            identifier_value=item.new_value,
                            valid_from=event.effective_date,
                        )
                    )
                    any_changed = True
                    lst_changes.append(
                        {
                            "identifier_type": str(item.identifier_type),
                            "mode": "add",
                            "new_value": opened.identifier_value,
                        }
                    )
            else:
                assert item.new_value is not None
                existing = await uow.listing_identifiers.list_listing_identifiers(
                    listing.listing_id,
                    identifier_type=item.identifier_type,
                )
                active = next((r for r in existing if r.valid_to is None), None)
                if (
                    active is not None
                    and active.identifier_value == item.new_value
                    and event.effective_date >= active.valid_from
                ):
                    lst_changes.append(
                        {
                            "identifier_type": str(item.identifier_type),
                            "mode": "transition",
                            "new_value": active.identifier_value,
                            "noop": True,
                        }
                    )
                    continue

                trans = ListingIdentifierTransition(
                    identifier_type=item.identifier_type,
                    identifier_value=item.new_value,
                    effective_date=event.effective_date,
                )
                has_later_closed = any(
                    r.valid_to is not None and event.effective_date < r.valid_to
                    for r in existing
                )
                is_out_of_order = (
                    (active is not None and event.effective_date <= active.valid_from)
                    or (active is None and has_later_closed)
                )
                if is_out_of_order:
                    if not options.allow_historical_splice:
                        raise TemporalValidationError(
                            f"OUT_OF_ORDER_EFFECTIVE_DATE: listing {item.identifier_type} "
                            f"change effective_date ({event.effective_date}) precedes active "
                            "interval; pass allow_historical_splice=True for backfills",
                            error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
                        )
                    res = await uow.listing_identifiers.splice_listing_identifier(
                        listing.listing_id, trans
                    )
                else:
                    res = await uow.listing_identifiers.transition_listing_identifier(
                        listing.listing_id, trans
                    )
                if res.changed:
                    any_changed = True
                lst_changes.append(
                    {
                        "identifier_type": str(item.identifier_type),
                        "mode": "transition",
                        "old_value": res.closed.identifier_value if res.closed else None,
                        "new_value": res.opened.identifier_value,
                        "spliced": is_out_of_order,
                    }
                )

    return (
        any_changed,
        {"security_identifiers": sec_changes, "listing_identifiers": lst_changes},
        affected,
        None,
    )

