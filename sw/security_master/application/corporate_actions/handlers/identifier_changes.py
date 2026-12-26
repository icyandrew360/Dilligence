"""Corporate action handler for security-level and listing-level identifier changes."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any
from uuid import UUID

from sw.security_master.application.corporate_actions.resolvers import (
    lock_issuers,
    resolve_instrument,
    resolve_listing,
)
from sw.security_master.domain.enums import (
    AffectedEntityRole,
    AffectedEntityType,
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
    IdentifierChangeEvent,
    ListingIdentifierChangeItem,
    SecurityIdentifierChangeItem,
)
from sw.security_master.domain.models.identifier import (
    ListingIdentifierCreate,
    ListingIdentifierTransition,
    SecurityIdentifierCreate,
    SecurityIdentifierTransition,
)
from sw.security_master.domain.models.instrument import Instrument
from sw.security_master.domain.models.listing import Listing
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork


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


async def _close_security_identifier_item(
    uow: SecurityMasterUnitOfWork,
    inst: Instrument,
    item: SecurityIdentifierChangeItem,
    effective_date: date,
) -> tuple[bool, dict[str, Any]]:
    if item.previous_identifier_id is not None:
        existing_typed = await uow.security_identifiers.list_security_identifiers(
            inst.instrument_id,
            identifier_type=item.identifier_type,
        )
        matched = next(
            (r for r in existing_typed if r.identifier_id == item.previous_identifier_id),
            None,
        )
        if matched is None:
            raise EntityNotFoundError(
                f"SecurityIdentifier {item.previous_identifier_id} "
                f"({item.identifier_type}) not found for instrument {inst.instrument_id}"
            )
        closed = await uow.security_identifiers.close_security_identifier(
            item.previous_identifier_id,
            effective_date,
        )
    else:
        closed = await uow.security_identifiers.close_active_security_identifier(
            inst.instrument_id,
            item.identifier_type,
            effective_date,
            identifier_value=item.previous_value,
        )
    return True, {
        "identifier_type": str(item.identifier_type),
        "mode": "close",
        "closed_value": closed.identifier_value,
    }


async def _add_security_identifier_item(
    uow: SecurityMasterUnitOfWork,
    inst: Instrument,
    item: SecurityIdentifierChangeItem,
    effective_date: date,
) -> tuple[bool, dict[str, Any]]:
    assert item.new_value is not None
    existing = await uow.security_identifiers.list_security_identifiers(
        inst.instrument_id,
        identifier_type=item.identifier_type,
    )
    already = next(
        (r for r in existing if r.identifier_value == item.new_value and r.valid_to is None),
        None,
    )
    if already is not None:
        return False, {
            "identifier_type": str(item.identifier_type),
            "mode": "add",
            "new_value": already.identifier_value,
            "noop": True,
        }

    opened = await uow.security_identifiers.add_security_identifier(
        SecurityIdentifierCreate(
            instrument_id=inst.instrument_id,
            identifier_type=item.identifier_type,
            identifier_value=item.new_value,
            valid_from=effective_date,
        )
    )
    return True, {
        "identifier_type": str(item.identifier_type),
        "mode": "add",
        "new_value": opened.identifier_value,
    }


async def _transition_security_identifier_item(
    uow: SecurityMasterUnitOfWork,
    inst: Instrument,
    item: SecurityIdentifierChangeItem,
    effective_date: date,
    options: CorporateActionApplyOptions,
) -> tuple[bool, dict[str, Any]]:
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
                if r.identifier_value == item.new_value and effective_date >= r.valid_from
            ),
            None,
        )
        if already_figi is not None:
            return False, {
                "identifier_type": str(item.identifier_type),
                "mode": "transition",
                "new_value": already_figi.identifier_value,
                "noop": True,
            }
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
        and effective_date >= target_active.valid_from
    ):
        return False, {
            "identifier_type": str(item.identifier_type),
            "mode": "transition",
            "new_value": target_active.identifier_value,
            "noop": True,
        }

    trans = SecurityIdentifierTransition(
        identifier_type=item.identifier_type,
        identifier_value=item.new_value,
        effective_date=effective_date,
        previous_value=item.previous_value,
        previous_identifier_id=item.previous_identifier_id,
    )
    has_later_closed = any(
        r.valid_to is not None and effective_date < r.valid_to for r in existing
    )
    is_out_of_order = (
        (target_active is not None and effective_date <= target_active.valid_from)
        or (target_active is None and has_later_closed)
    )
    if is_out_of_order:
        if not options.allow_historical_splice:
            raise TemporalValidationError(
                f"OUT_OF_ORDER_EFFECTIVE_DATE: {item.identifier_type} change "
                f"effective_date ({effective_date}) precedes active interval; "
                "pass allow_historical_splice=True for scalar historical backfills",
                error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
            )
        res = await uow.security_identifiers.splice_security_identifier(inst.instrument_id, trans)
    else:
        res = await uow.security_identifiers.transition_security_identifier(
            inst.instrument_id, trans
        )
    return res.changed, {
        "identifier_type": str(item.identifier_type),
        "mode": "transition",
        "old_value": res.closed.identifier_value if res.closed else None,
        "new_value": res.opened.identifier_value,
        "spliced": is_out_of_order,
    }


async def _apply_security_identifier_item(
    uow: SecurityMasterUnitOfWork,
    inst: Instrument,
    item: SecurityIdentifierChangeItem,
    effective_date: date,
    options: CorporateActionApplyOptions,
) -> tuple[bool, dict[str, Any]]:
    if item.mode == "close":
        return await _close_security_identifier_item(uow, inst, item, effective_date)
    if item.mode == "add":
        return await _add_security_identifier_item(uow, inst, item, effective_date)
    return await _transition_security_identifier_item(uow, inst, item, effective_date, options)


async def _close_listing_identifier_item(
    uow: SecurityMasterUnitOfWork,
    listing: Listing,
    item: ListingIdentifierChangeItem,
    effective_date: date,
) -> tuple[bool, dict[str, Any]]:
    closed = await uow.listing_identifiers.close_active_listing_identifier(
        listing.listing_id,
        item.identifier_type,
        effective_date,
    )
    return True, {
        "identifier_type": str(item.identifier_type),
        "mode": "close",
        "closed_value": closed.identifier_value,
    }


async def _add_listing_identifier_item(
    uow: SecurityMasterUnitOfWork,
    listing: Listing,
    item: ListingIdentifierChangeItem,
    effective_date: date,
) -> tuple[bool, dict[str, Any]]:
    assert item.new_value is not None
    existing = await uow.listing_identifiers.list_listing_identifiers(
        listing.listing_id,
        identifier_type=item.identifier_type,
    )
    already = next(
        (r for r in existing if r.identifier_value == item.new_value and r.valid_to is None),
        None,
    )
    if already is not None:
        return False, {
            "identifier_type": str(item.identifier_type),
            "mode": "add",
            "new_value": already.identifier_value,
            "noop": True,
        }

    opened = await uow.listing_identifiers.add_listing_identifier(
        ListingIdentifierCreate(
            listing_id=listing.listing_id,
            identifier_type=item.identifier_type,
            identifier_value=item.new_value,
            valid_from=effective_date,
        )
    )
    return True, {
        "identifier_type": str(item.identifier_type),
        "mode": "add",
        "new_value": opened.identifier_value,
    }


async def _transition_listing_identifier_item(
    uow: SecurityMasterUnitOfWork,
    listing: Listing,
    item: ListingIdentifierChangeItem,
    effective_date: date,
    options: CorporateActionApplyOptions,
) -> tuple[bool, dict[str, Any]]:
    assert item.new_value is not None
    existing = await uow.listing_identifiers.list_listing_identifiers(
        listing.listing_id,
        identifier_type=item.identifier_type,
    )
    active = next((r for r in existing if r.valid_to is None), None)
    if (
        active is not None
        and active.identifier_value == item.new_value
        and effective_date >= active.valid_from
    ):
        return False, {
            "identifier_type": str(item.identifier_type),
            "mode": "transition",
            "new_value": active.identifier_value,
            "noop": True,
        }

    trans = ListingIdentifierTransition(
        identifier_type=item.identifier_type,
        identifier_value=item.new_value,
        effective_date=effective_date,
    )
    has_later_closed = any(
        r.valid_to is not None and effective_date < r.valid_to for r in existing
    )
    is_out_of_order = (
        (active is not None and effective_date <= active.valid_from)
        or (active is None and has_later_closed)
    )
    if is_out_of_order:
        if not options.allow_historical_splice:
            raise TemporalValidationError(
                f"OUT_OF_ORDER_EFFECTIVE_DATE: listing {item.identifier_type} "
                f"change effective_date ({effective_date}) precedes active "
                "interval; pass allow_historical_splice=True for backfills",
                error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
            )
        res = await uow.listing_identifiers.splice_listing_identifier(listing.listing_id, trans)
    else:
        res = await uow.listing_identifiers.transition_listing_identifier(
            listing.listing_id, trans
        )
    return res.changed, {
        "identifier_type": str(item.identifier_type),
        "mode": "transition",
        "old_value": res.closed.identifier_value if res.closed else None,
        "new_value": res.opened.identifier_value,
        "spliced": is_out_of_order,
    }


async def _apply_listing_identifier_item(
    uow: SecurityMasterUnitOfWork,
    listing: Listing,
    item: ListingIdentifierChangeItem,
    effective_date: date,
    options: CorporateActionApplyOptions,
) -> tuple[bool, dict[str, Any]]:
    if item.mode == "close":
        return await _close_listing_identifier_item(uow, listing, item, effective_date)
    if item.mode == "add":
        return await _add_listing_identifier_item(uow, listing, item, effective_date)
    return await _transition_listing_identifier_item(uow, listing, item, effective_date, options)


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
            changed, detail = await _apply_security_identifier_item(
                uow, inst, item, event.effective_date, options
            )
            any_changed = any_changed or changed
            sec_changes.append(detail)

    if listing is not None and event.listing_identifiers:
        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.LISTING,
                entity_id=listing.listing_id,
                role=AffectedEntityRole.TARGET,
            )
        )
        for item in event.listing_identifiers:
            changed, detail = await _apply_listing_identifier_item(
                uow, listing, item, event.effective_date, options
            )
            any_changed = any_changed or changed
            lst_changes.append(detail)

    return (
        any_changed,
        {"security_identifiers": sec_changes, "listing_identifiers": lst_changes},
        affected,
        None,
    )
