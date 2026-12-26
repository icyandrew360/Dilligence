"""Corporate action handler for single-listing and full-instrument delistings & cascades."""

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
from sw.security_master.domain.exceptions import TemporalValidationError
from sw.security_master.domain.models.corporate_action import (
    CorporateActionAffectedEntity,
    DelistingEvent,
)
from sw.security_master.domain.models.instrument import Instrument
from sw.security_master.domain.models.listing import Listing
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services.corporate_actions.lifecycle import (
    reelect_primary_listing,
    terminate_instrument_and_cascade_issuer,
)
from sw.security_master.services.corporate_actions.resolvers import (
    lock_issuers,
    resolve_instrument,
    resolve_listing,
)


async def apply_delisting(
    uow: SecurityMasterUnitOfWork,
    event: DelistingEvent,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    """Delist one or all listings of an instrument, re-elect primary, and cascade status."""
    affected: list[CorporateActionAffectedEntity] = []
    single_listing_id: UUID | None = None
    inst: Instrument

    if event.listing is not None:
        lst = await resolve_listing(uow, event.listing, event.effective_date)
        loaded_inst = await uow.instruments.get_instrument(lst.instrument_id)
        assert loaded_inst is not None
        inst = loaded_inst
        if not event.delist_all_listings:
            single_listing_id = lst.listing_id
    else:
        assert event.instrument is not None
        inst = await resolve_instrument(uow, event.instrument, event.effective_date)

    # Lock issuer before enumerating listings so concurrent listing creation cannot be missed.
    await lock_issuers(uow, {inst.issuer_id})

    fresh_inst = await uow.instruments.get_instrument(inst.instrument_id)
    assert fresh_inst is not None
    inst = fresh_inst

    target_listings: list[Listing]
    if single_listing_id is not None:
        fresh_single = await uow.listings.get_listing(single_listing_id)
        assert fresh_single is not None
        target_listings = [fresh_single]
    else:
        all_listings = await uow.listings.list_by_instrument(inst.instrument_id)
        non_delisted = [lst for lst in all_listings if lst.status != ListingStatus.DELISTED]
        already_delisted = [lst for lst in all_listings if lst.status == ListingStatus.DELISTED]
        if non_delisted:
            target_listings = non_delisted
        elif already_delisted:
            # All listings are already delisted: verify idempotent match vs. conflicting delisting.
            conflicting = [
                lst
                for lst in already_delisted
                if lst.delisted_date != event.effective_date or lst.delisting_reason != event.reason
            ]
            if conflicting and inst.status != InstrumentStatus.ACTIVE:
                first = conflicting[0]
                raise TemporalValidationError(
                    f"Instrument {inst.instrument_id} listing {first.listing_id} is already "
                    f"delisted on {first.delisted_date} (reason={first.delisting_reason})"
                )
            target_listings = already_delisted
        else:
            target_listings = []

    delisted_ids: list[str] = []
    any_changed = False
    had_primary_listing = False

    for fresh in target_listings:
        if fresh.status == ListingStatus.DELISTED:
            if fresh.delisted_date == event.effective_date and fresh.delisting_reason == event.reason:
                affected.append(
                    CorporateActionAffectedEntity(
                        entity_type=AffectedEntityType.LISTING,
                        entity_id=fresh.listing_id,
                        role=AffectedEntityRole.TARGET,
                    )
                )
                continue
            raise TemporalValidationError(
                f"Listing {fresh.listing_id} is already delisted on {fresh.delisted_date}"
            )
        if fresh.listed_date is not None and event.effective_date <= fresh.listed_date:
            raise TemporalValidationError(
                f"OUT_OF_ORDER_EFFECTIVE_DATE: delisted_date ({event.effective_date}) must be "
                f"strictly after listed_date ({fresh.listed_date}) for listing {fresh.listing_id}",
                error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
            )
        if fresh.is_primary:
            had_primary_listing = True
        await uow.listings.delist_listing(
            fresh.listing_id,
            event.effective_date,
            event.reason,
            close_active_tickers=True,
            close_active_identifiers=True,
        )
        any_changed = True
        delisted_ids.append(str(fresh.listing_id))
        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.LISTING,
                entity_id=fresh.listing_id,
                role=AffectedEntityRole.TARGET,
            )
        )

    remaining_active_listings = await uow.listings.list_active_by_instrument(inst.instrument_id)
    promoted_listing_id: str | None = None
    instrument_cascaded = False
    issuer_cascaded = False
    promoted_instrument_id: str | None = None
    closed_sec_ids: list[str] = []

    if remaining_active_listings:
        if had_primary_listing or event.promote_listing is not None:
            promoted = await reelect_primary_listing(
                uow,
                inst.instrument_id,
                effective_date=event.effective_date,
                promote_ref=event.promote_listing,
                auto_reelect=event.auto_reelect_primary,
            )
            if promoted is not None:
                any_changed = True
                promoted_listing_id = str(promoted.listing_id)
                affected.append(
                    CorporateActionAffectedEntity(
                        entity_type=AffectedEntityType.LISTING,
                        entity_id=promoted.listing_id,
                        role=AffectedEntityRole.PROMOTED_PRIMARY,
                    )
                )
    elif event.cascade_instrument:
        inst_status = (
            InstrumentStatus.BANKRUPT
            if event.reason == DelistingReason.BANKRUPTCY
            else InstrumentStatus.MERGED
            if event.reason == DelistingReason.MERGER
            else InstrumentStatus.DELISTED
        )
        issuer_status = (
            IssuerStatus.BANKRUPT
            if event.reason == DelistingReason.BANKRUPTCY
            else IssuerStatus.MERGED
            if event.reason == DelistingReason.MERGER
            else IssuerStatus.INACTIVE
        )
        (
            casc_changed,
            closed_sec_ids,
            instrument_cascaded,
            issuer_cascaded,
            promoted_inst,
        ) = await terminate_instrument_and_cascade_issuer(
            uow,
            inst=inst,
            effective_date=event.effective_date,
            target_instrument_status=inst_status,
            target_issuer_status=issuer_status,
            cascade_issuer=event.cascade_issuer,
            close_issuer_history=event.close_issuer_history,
            auto_reelect_primary=event.auto_reelect_primary,
            promote_instrument_ref=event.promote_instrument,
            affected=affected,
        )
        any_changed = any_changed or casc_changed
        if promoted_inst is not None:
            promoted_instrument_id = str(promoted_inst.instrument_id)

    affected.append(
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.INSTRUMENT,
            entity_id=inst.instrument_id,
            role=AffectedEntityRole.CASCADED if instrument_cascaded else AffectedEntityRole.TARGET,
        )
    )
    summary = {
        "instrument_id": str(inst.instrument_id),
        "delisted_listing_ids": delisted_ids,
        "reason": str(event.reason) if event.reason else None,
        "promoted_primary_listing_id": promoted_listing_id,
        "instrument_cascaded": instrument_cascaded,
        "closed_security_identifier_ids": closed_sec_ids,
        "issuer_cascaded": issuer_cascaded,
        "promoted_primary_instrument_id": promoted_instrument_id,
    }
    return any_changed, summary, affected, None

