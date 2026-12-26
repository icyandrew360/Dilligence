"""Corporate action handlers for exchange transfers, issuer renames, primary & status updates."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sw.security_master.domain.enums import (
    AffectedEntityRole,
    AffectedEntityType,
    DelistingReason,
    InstrumentStatus,
    IssuerStatus,
    ListingStatus,
)
from sw.security_master.domain.exceptions import (
    DomainConstraintError,
    TemporalValidationError,
)
from sw.security_master.domain.models.corporate_action import (
    CorporateActionAffectedEntity,
    CorporateActionApplyOptions,
    DelistingEvent,
    ExchangeTransferEvent,
    IssuerRenameEvent,
    PrimaryUpdateEvent,
    StatusUpdateEvent,
)
from sw.security_master.domain.models.identifier import ListingIdentifierCreate
from sw.security_master.domain.models.instrument import Instrument, InstrumentUpdate
from sw.security_master.domain.models.issuer import (
    IssuerHistoryTransition,
    IssuerUpdate,
    canonicalize_cik,
)
from sw.security_master.domain.models.listing import ListingCreate, ListingUpdate
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services.corporate_actions.handlers.delisting import apply_delisting
from sw.security_master.services.corporate_actions.lifecycle import (
    TERMINAL_INSTRUMENT_STATUSES,
    reelect_primary_instrument,
    reelect_primary_listing,
)
from sw.security_master.services.corporate_actions.resolvers import (
    lock_issuers,
    resolve_instrument,
    resolve_issuer,
    resolve_listing,
)


async def apply_exchange_transfer(
    uow: SecurityMasterUnitOfWork,
    event: ExchangeTransferEvent,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    """Transfer a listing to a new Operating MIC while preserving instrument_id continuity."""
    old_listing = await resolve_listing(uow, event.listing, event.effective_date)
    inst = await uow.instruments.get_instrument(old_listing.instrument_id)
    assert inst is not None
    await lock_issuers(uow, {inst.issuer_id})

    old_listing = await uow.listings.get_listing(old_listing.listing_id)
    assert old_listing is not None
    if old_listing.exchange == event.new_exchange:
        raise DomainConstraintError(
            f"ExchangeTransferEvent requires new_exchange ({event.new_exchange}) to differ "
            f"from current exchange ({old_listing.exchange})"
        )

    existing_listings = await uow.listings.list_by_instrument(inst.instrument_id)
    active_on_dest = [
        lst
        for lst in existing_listings
        if lst.exchange == event.new_exchange and lst.status != ListingStatus.DELISTED
    ]

    # Idempotent no-op detection when re-applied directly without a ledger hit
    if (
        old_listing.status == ListingStatus.DELISTED
        and old_listing.delisted_date == event.effective_date
    ):
        matched_dest = next(
            (lst for lst in active_on_dest if lst.listed_date == event.effective_date),
            None,
        )
        if matched_dest is not None:
            dest_ticker = await uow.listings.get_active_ticker(matched_dest.listing_id)
            if event.new_ticker is None or (
                dest_ticker is not None and dest_ticker.ticker == event.new_ticker
            ):
                return (
                    False,
                    {
                        "instrument_id": str(inst.instrument_id),
                        "old_listing_id": str(old_listing.listing_id),
                        "old_exchange": old_listing.exchange,
                        "new_listing_id": str(matched_dest.listing_id),
                        "new_exchange": matched_dest.exchange,
                        "ticker": dest_ticker.ticker if dest_ticker else None,
                        "is_primary": matched_dest.is_primary,
                        "noop": True,
                    },
                    [
                        CorporateActionAffectedEntity(
                            entity_type=AffectedEntityType.INSTRUMENT,
                            entity_id=inst.instrument_id,
                            role=AffectedEntityRole.TARGET,
                        ),
                        CorporateActionAffectedEntity(
                            entity_type=AffectedEntityType.LISTING,
                            entity_id=old_listing.listing_id,
                            role=AffectedEntityRole.PREDECESSOR,
                        ),
                        CorporateActionAffectedEntity(
                            entity_type=AffectedEntityType.LISTING,
                            entity_id=matched_dest.listing_id,
                            role=AffectedEntityRole.TARGET,
                        ),
                    ],
                    None,
                )

    if old_listing.status == ListingStatus.DELISTED:
        raise TemporalValidationError(
            f"Cannot transfer already-delisted listing {old_listing.listing_id}"
        )
    if active_on_dest:
        raise DomainConstraintError(
            f"Instrument {inst.instrument_id} already has an active listing on "
            f"exchange '{event.new_exchange}' ({active_on_dest[0].listing_id})"
        )

    old_active_ticker = await uow.listings.get_active_ticker(old_listing.listing_id)
    target_ticker = event.new_ticker or (
        old_active_ticker.ticker if old_active_ticker is not None else None
    )
    if target_ticker is None:
        raise TemporalValidationError(
            f"Listing {old_listing.listing_id} has no active ticker and new_ticker was omitted"
        )
    target_currency = event.new_currency or old_listing.currency

    if old_listing.listed_date is not None and event.effective_date <= old_listing.listed_date:
        raise TemporalValidationError(
            f"OUT_OF_ORDER_EFFECTIVE_DATE: exchange_transfer effective_date "
            f"({event.effective_date}) must be strictly after listed_date "
            f"({old_listing.listed_date})",
            error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
        )

    was_primary = old_listing.is_primary
    await uow.listings.delist_listing(
        old_listing.listing_id,
        event.effective_date,
        DelistingReason.VOLUNTARY,
        close_active_tickers=True,
        close_active_identifiers=True,
    )

    new_is_primary = bool(event.preserve_primary and was_primary)
    new_listing, new_ticker_row = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst.instrument_id,
            exchange=event.new_exchange,
            currency=target_currency,
            is_primary=new_is_primary,
            listed_date=event.effective_date,
        ),
        target_ticker,
        valid_from=event.effective_date,
        replace_primary=new_is_primary,
    )
    for ident_spec in event.new_listing_identifiers:
        await uow.listing_identifiers.add_listing_identifier(
            ListingIdentifierCreate(
                listing_id=new_listing.listing_id,
                identifier_type=ident_spec.identifier_type,
                identifier_value=ident_spec.identifier_value,
                valid_from=event.effective_date,
            )
        )

    affected = [
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.INSTRUMENT,
            entity_id=inst.instrument_id,
            role=AffectedEntityRole.TARGET,
        ),
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.LISTING,
            entity_id=old_listing.listing_id,
            role=AffectedEntityRole.PREDECESSOR,
        ),
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.LISTING,
            entity_id=new_listing.listing_id,
            role=AffectedEntityRole.CREATED,
        ),
    ]

    promoted_primary_id: str | None = None
    if was_primary and not event.preserve_primary:
        promoted = await reelect_primary_listing(
            uow,
            inst.instrument_id,
            effective_date=event.effective_date,
            promote_ref=None,
            auto_reelect=True,
            exclude_listing_id=new_listing.listing_id,
        )
        if promoted is not None:
            promoted_primary_id = str(promoted.listing_id)
            affected.append(
                CorporateActionAffectedEntity(
                    entity_type=AffectedEntityType.LISTING,
                    entity_id=promoted.listing_id,
                    role=AffectedEntityRole.PROMOTED_PRIMARY,
                )
            )

    summary = {
        "instrument_id": str(inst.instrument_id),
        "old_listing_id": str(old_listing.listing_id),
        "old_exchange": old_listing.exchange,
        "new_listing_id": str(new_listing.listing_id),
        "new_exchange": new_listing.exchange,
        "ticker": new_ticker_row.ticker,
        "is_primary": new_listing.is_primary,
        "promoted_primary_listing_id": promoted_primary_id,
    }
    return True, summary, affected, None


async def apply_issuer_rename(
    uow: SecurityMasterUnitOfWork,
    event: IssuerRenameEvent,
    options: CorporateActionApplyOptions,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    """Transition or historically splice an issuer's legal name, CIK, or country."""
    issuer = await resolve_issuer(uow, event.issuer, event.effective_date)
    await lock_issuers(uow, {issuer.issuer_id})

    existing_history = await uow.issuers.list_issuer_history(issuer.issuer_id)
    active = next((h for h in existing_history if h.valid_to is None), None)
    containing = next(
        (
            h
            for h in existing_history
            if h.valid_from <= event.effective_date
            and (h.valid_to is None or event.effective_date < h.valid_to)
        ),
        None,
    )
    fallback_row = active if active is not None else containing

    effective_cik = (
        event.cik
        if event.cik is not None
        else (canonicalize_cik(fallback_row.cik) if fallback_row and fallback_row.cik else None)
    )
    effective_country = (
        event.country
        if event.country is not None
        else (fallback_row.country if fallback_row else None)
    )

    active_cik = canonicalize_cik(active.cik) if (active and active.cik) else None
    if (
        active is not None
        and active.legal_name == event.legal_name
        and active_cik == effective_cik
        and active.country == effective_country
        and event.effective_date >= active.valid_from
    ):
        return (
            False,
            {
                "issuer_id": str(issuer.issuer_id),
                "legal_name": active.legal_name,
                "noop": True,
            },
            [
                CorporateActionAffectedEntity(
                    entity_type=AffectedEntityType.ISSUER,
                    entity_id=issuer.issuer_id,
                    role=AffectedEntityRole.TARGET,
                )
            ],
            None,
        )

    trans = IssuerHistoryTransition(
        legal_name=event.legal_name,
        cik=effective_cik,
        country=effective_country,
        effective_date=event.effective_date,
    )
    has_later_closed = any(
        h.valid_to is not None and event.effective_date < h.valid_to for h in existing_history
    )
    is_out_of_order = (
        (active is not None and event.effective_date <= active.valid_from)
        or (active is None and has_later_closed)
    )
    if is_out_of_order:
        if not options.allow_historical_splice:
            ref_from = (
                active.valid_from
                if active is not None
                else (containing.valid_from if containing is not None else None)
            )
            raise TemporalValidationError(
                f"OUT_OF_ORDER_EFFECTIVE_DATE: issuer_rename effective_date "
                f"({event.effective_date}) <= active valid_from ({ref_from}); "
                "pass allow_historical_splice=True for scalar historical backfills",
                error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
            )
        res = await uow.issuers.splice_issuer_history(issuer.issuer_id, trans)
    else:
        res = await uow.issuers.transition_issuer_history(issuer.issuer_id, trans)

    affected = [
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.ISSUER,
            entity_id=issuer.issuer_id,
            role=AffectedEntityRole.TARGET,
        )
    ]
    summary = {
        "issuer_id": str(issuer.issuer_id),
        "old_legal_name": res.closed.legal_name if res.closed else None,
        "new_legal_name": res.opened.legal_name,
        "cik": res.opened.cik,
        "country": res.opened.country,
        "spliced": is_out_of_order,
    }
    return res.changed, summary, affected, None


async def apply_primary_update(
    uow: SecurityMasterUnitOfWork,
    event: PrimaryUpdateEvent,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    """Promote an active instrument or listing to is_primary=True."""
    if event.instrument is not None:
        inst = await resolve_instrument(
            uow,
            event.instrument,
            event.effective_date,
            prefer_effective_date=True,
        )
        await lock_issuers(uow, {inst.issuer_id})
        inst = await uow.instruments.get_instrument(inst.instrument_id)
        assert inst is not None
        if inst.status != InstrumentStatus.ACTIVE:
            raise DomainConstraintError(
                f"Cannot promote non-active instrument {inst.instrument_id} "
                f"(status={inst.status}) to is_primary=True"
            )
        if inst.is_primary:
            return (
                False,
                {"instrument_id": str(inst.instrument_id), "is_primary": True, "noop": True},
                [
                    CorporateActionAffectedEntity(
                        entity_type=AffectedEntityType.INSTRUMENT,
                        entity_id=inst.instrument_id,
                        role=AffectedEntityRole.TARGET,
                    )
                ],
                None,
            )
        promoted = await uow.instruments.set_primary_instrument(inst.issuer_id, inst.instrument_id)
        return (
            True,
            {
                "issuer_id": str(inst.issuer_id),
                "instrument_id": str(promoted.instrument_id),
                "is_primary": True,
            },
            [
                CorporateActionAffectedEntity(
                    entity_type=AffectedEntityType.INSTRUMENT,
                    entity_id=promoted.instrument_id,
                    role=AffectedEntityRole.PROMOTED_PRIMARY,
                ),
                CorporateActionAffectedEntity(
                    entity_type=AffectedEntityType.ISSUER,
                    entity_id=inst.issuer_id,
                    role=AffectedEntityRole.TARGET,
                ),
            ],
            None,
        )

    assert event.listing is not None
    lst = await resolve_listing(
        uow,
        event.listing,
        event.effective_date,
        prefer_effective_date=True,
    )
    inst = await uow.instruments.get_instrument(lst.instrument_id)
    assert inst is not None
    await lock_issuers(uow, {inst.issuer_id})
    lst = await uow.listings.get_listing(lst.listing_id)
    assert lst is not None
    if lst.status != ListingStatus.ACTIVE:
        raise DomainConstraintError(
            f"Cannot promote non-active listing {lst.listing_id} "
            f"(status={lst.status}) to is_primary=True"
        )
    if lst.is_primary:
        return (
            False,
            {"listing_id": str(lst.listing_id), "is_primary": True, "noop": True},
            [
                CorporateActionAffectedEntity(
                    entity_type=AffectedEntityType.LISTING,
                    entity_id=lst.listing_id,
                    role=AffectedEntityRole.TARGET,
                )
            ],
            None,
        )
    promoted_lst = await uow.listings.set_primary_listing(lst.instrument_id, lst.listing_id)
    return (
        True,
        {
            "instrument_id": str(lst.instrument_id),
            "listing_id": str(promoted_lst.listing_id),
            "is_primary": True,
        },
        [
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.LISTING,
                entity_id=promoted_lst.listing_id,
                role=AffectedEntityRole.PROMOTED_PRIMARY,
            ),
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.INSTRUMENT,
                entity_id=lst.instrument_id,
                role=AffectedEntityRole.TARGET,
            ),
        ],
        None,
    )


async def apply_status_update(
    uow: SecurityMasterUnitOfWork,
    event: StatusUpdateEvent,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    """Update status on an issuer, instrument, or listing with lifecycle window maintenance."""
    affected: list[CorporateActionAffectedEntity] = []

    if event.issuer is not None:
        assert event.issuer_status is not None
        issuer = await resolve_issuer(uow, event.issuer, event.effective_date)
        await lock_issuers(uow, {issuer.issuer_id})
        issuer = await uow.issuers.get_issuer(issuer.issuer_id)
        assert issuer is not None
        changed = issuer.status != event.issuer_status
        if changed:
            await uow.issuers.update_issuer(
                issuer.issuer_id, IssuerUpdate(status=event.issuer_status)
            )
        if event.close_issuer_history and event.issuer_status != IssuerStatus.ACTIVE:
            active_hist = await uow.issuers.get_active_issuer_history(issuer.issuer_id)
            if active_hist is not None:
                await uow.issuers.close_active_issuer_history(
                    issuer.issuer_id, event.effective_date
                )
                changed = True
        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.ISSUER,
                entity_id=issuer.issuer_id,
                role=AffectedEntityRole.TARGET,
            )
        )
        return (
            changed,
            {
                "issuer_id": str(issuer.issuer_id),
                "old_status": str(issuer.status),
                "new_status": str(event.issuer_status),
            },
            affected,
            None,
        )

    if event.instrument is not None:
        assert event.instrument_status is not None
        inst = await resolve_instrument(
            uow,
            event.instrument,
            event.effective_date,
            prefer_effective_date=True,
        )
        await lock_issuers(uow, {inst.issuer_id})
        inst = await uow.instruments.get_instrument(inst.instrument_id)
        assert inst is not None

        is_terminal = event.instrument_status in TERMINAL_INSTRUMENT_STATUSES
        changed = False
        closed_sec_ids: list[str] = []
        promoted_inst: Instrument | None = None

        if is_terminal and event.close_active_windows:
            closed_rows = await uow.security_identifiers.close_all_active_security_identifiers(
                inst.instrument_id, event.effective_date
            )
            if closed_rows:
                changed = True
                closed_sec_ids = [str(r.identifier_id) for r in closed_rows]

        was_primary = inst.is_primary
        patch: dict[str, Any] = {}
        if inst.status != event.instrument_status:
            patch["status"] = event.instrument_status
        if is_terminal and inst.is_primary:
            patch["is_primary"] = False
        if patch:
            await uow.instruments.update_instrument(
                inst.instrument_id, InstrumentUpdate(**patch)
            )
            changed = True

        if is_terminal and was_primary and event.auto_reelect_primary:
            promoted_inst = await reelect_primary_instrument(
                uow,
                inst.issuer_id,
                effective_date=event.effective_date,
                promote_ref=None,
                auto_reelect=True,
            )
            if promoted_inst is not None:
                changed = True
                affected.append(
                    CorporateActionAffectedEntity(
                        entity_type=AffectedEntityType.INSTRUMENT,
                        entity_id=promoted_inst.instrument_id,
                        role=AffectedEntityRole.PROMOTED_PRIMARY,
                    )
                )

        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.INSTRUMENT,
                entity_id=inst.instrument_id,
                role=AffectedEntityRole.TARGET,
            )
        )
        return (
            changed,
            {
                "instrument_id": str(inst.instrument_id),
                "old_status": str(inst.status),
                "new_status": str(event.instrument_status),
                "closed_security_identifier_ids": closed_sec_ids,
                "promoted_primary_instrument_id": (
                    str(promoted_inst.instrument_id) if promoted_inst else None
                ),
            },
            affected,
            None,
        )

    assert event.listing is not None and event.listing_status is not None
    if event.listing_status == ListingStatus.DELISTED:
        delist_ev = DelistingEvent(
            source=event.source,
            external_event_id=event.external_event_id,
            effective_date=event.effective_date,
            announced_date=event.announced_date,
            sequence_no=event.sequence_no,
            notes=event.notes,
            listing=event.listing,
            reason=event.delisting_reason,
            cascade_instrument=False,
            cascade_issuer=False,
            auto_reelect_primary=event.auto_reelect_primary,
        )
        return await apply_delisting(uow, delist_ev)

    lst = await resolve_listing(
        uow,
        event.listing,
        event.effective_date,
        prefer_effective_date=True,
    )
    inst = await uow.instruments.get_instrument(lst.instrument_id)
    assert inst is not None
    await lock_issuers(uow, {inst.issuer_id})
    lst = await uow.listings.get_listing(lst.listing_id)
    assert lst is not None
    changed = lst.status != event.listing_status
    if changed:
        await uow.listings.update_listing(
            lst.listing_id, ListingUpdate(status=event.listing_status)
        )
    affected.append(
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.LISTING,
            entity_id=lst.listing_id,
            role=AffectedEntityRole.TARGET,
        )
    )
    return (
        changed,
        {
            "listing_id": str(lst.listing_id),
            "old_status": str(lst.status),
            "new_status": str(event.listing_status),
        },
        affected,
        None,
    )

