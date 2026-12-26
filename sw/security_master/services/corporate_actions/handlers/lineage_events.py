"""Corporate action handlers for lineage-producing events (M&A, bankruptcy, spinoff, conversion)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sw.security_master.domain.enums import (
    AffectedEntityRole,
    AffectedEntityType,
    DelistingReason,
    InstrumentStatus,
    IssuerStatus,
    LineageEventType,
    ListingStatus,
)
from sw.security_master.domain.exceptions import TemporalValidationError
from sw.security_master.domain.models.corporate_action import (
    AcquisitionEvent,
    BankruptcyEvent,
    ConversionEvent,
    CorporateActionAffectedEntity,
    InstrumentRef,
    MergerEvent,
    SpinoffEvent,
    SuccessorEntitySpec,
)
from sw.security_master.domain.models.instrument import Instrument
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services.corporate_actions.lifecycle import (
    append_lineage_edge_idempotent,
    bootstrap_successor,
    resolve_successor_spec_issuer_id_for_lock,
    terminate_instrument_and_cascade_issuer,
)
from sw.security_master.services.corporate_actions.resolvers import (
    lock_issuers,
    resolve_instrument,
)


async def apply_combination(
    uow: SecurityMasterUnitOfWork,
    event: MergerEvent | AcquisitionEvent,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    """Apply a merger or acquisition terminating the predecessor and appending lineage."""
    lineage_type = (
        LineageEventType.MERGER
        if isinstance(event, MergerEvent)
        else LineageEventType.ACQUISITION
    )
    return await _apply_terminating_lineage_workflow(
        uow,
        predecessor_ref=event.predecessor,
        successor_ref=event.successor,
        successor_spec=event.successor_spec,
        lineage_event_type=lineage_type,
        effective_date=event.effective_date,
        ratio=event.ratio,
        notes=event.notes,
        delisting_reason=DelistingReason.MERGER,
        target_instrument_status=InstrumentStatus.MERGED,
        target_issuer_status=IssuerStatus.MERGED,
        cascade_issuer=event.cascade_issuer,
        close_issuer_history=event.close_issuer_history,
        auto_reelect_primary=event.auto_reelect_primary,
        promote_instrument_ref=event.promote_instrument,
    )


async def apply_bankruptcy(
    uow: SecurityMasterUnitOfWork,
    event: BankruptcyEvent,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    """Apply a bankruptcy liquidation or reorganization terminating the predecessor."""
    return await _apply_terminating_lineage_workflow(
        uow,
        predecessor_ref=event.predecessor,
        successor_ref=event.successor,
        successor_spec=event.successor_spec,
        lineage_event_type=LineageEventType.BANKRUPTCY,
        effective_date=event.effective_date,
        ratio=event.ratio,
        notes=event.notes,
        delisting_reason=DelistingReason.BANKRUPTCY,
        target_instrument_status=InstrumentStatus.BANKRUPT,
        target_issuer_status=IssuerStatus.BANKRUPT,
        cascade_issuer=event.cascade_issuer,
        close_issuer_history=event.close_issuer_history,
        auto_reelect_primary=event.auto_reelect_primary,
        promote_instrument_ref=event.promote_instrument,
    )


async def _apply_terminating_lineage_workflow(
    uow: SecurityMasterUnitOfWork,
    *,
    predecessor_ref: InstrumentRef,
    successor_ref: InstrumentRef | None,
    successor_spec: SuccessorEntitySpec | None,
    lineage_event_type: LineageEventType,
    effective_date: date,
    ratio: Decimal | None,
    notes: str | None,
    delisting_reason: DelistingReason,
    target_instrument_status: InstrumentStatus,
    target_issuer_status: IssuerStatus,
    cascade_issuer: bool,
    close_issuer_history: bool,
    auto_reelect_primary: bool,
    promote_instrument_ref: InstrumentRef | None,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    pred = await resolve_instrument(uow, predecessor_ref, effective_date)
    succ: Instrument | None = None
    issuer_ids: set[UUID] = {pred.issuer_id}

    if successor_ref is not None:
        succ = await resolve_instrument(uow, successor_ref, effective_date)
        issuer_ids.add(succ.issuer_id)
    else:
        spec_issuer_id = await resolve_successor_spec_issuer_id_for_lock(
            uow, successor_spec, effective_date
        )
        if spec_issuer_id is not None:
            issuer_ids.add(spec_issuer_id)

    await lock_issuers(uow, issuer_ids)

    # Re-read under lock
    fresh_pred = await uow.instruments.get_instrument(pred.instrument_id)
    assert fresh_pred is not None
    pred = fresh_pred
    if succ is not None:
        fresh_succ = await uow.instruments.get_instrument(succ.instrument_id)
        assert fresh_succ is not None
        succ = fresh_succ

    affected: list[CorporateActionAffectedEntity] = [
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.INSTRUMENT,
            entity_id=pred.instrument_id,
            role=AffectedEntityRole.PREDECESSOR,
        ),
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.ISSUER,
            entity_id=pred.issuer_id,
            role=AffectedEntityRole.PREDECESSOR,
        ),
    ]

    any_changed = False
    created_successor = False
    if succ is None and successor_spec is not None:
        succ, created_successor, boot_affected = await bootstrap_successor(
            uow, successor_spec, effective_date
        )
        affected.extend(boot_affected)
        any_changed = any_changed or created_successor

    if succ is not None:
        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.INSTRUMENT,
                entity_id=succ.instrument_id,
                role=AffectedEntityRole.SUCCESSOR,
            )
        )
        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.ISSUER,
                entity_id=succ.issuer_id,
                role=AffectedEntityRole.SUCCESSOR,
            )
        )

    edge, edge_created = await append_lineage_edge_idempotent(
        uow,
        predecessor_id=pred.instrument_id,
        successor_id=succ.instrument_id if succ is not None else None,
        event_type=lineage_event_type,
        effective_date=effective_date,
        ratio=ratio,
        notes=notes,
    )
    any_changed = any_changed or edge_created
    affected.append(
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.LINEAGE,
            entity_id=edge.lineage_id,
            role=AffectedEntityRole.CREATED if edge_created else AffectedEntityRole.TARGET,
        )
    )

    delisted_ids: list[str] = []
    for lst in await uow.listings.list_by_instrument(pred.instrument_id):
        if lst.status == ListingStatus.DELISTED:
            continue
        if lst.listed_date is not None and effective_date <= lst.listed_date:
            raise TemporalValidationError(
                f"OUT_OF_ORDER_EFFECTIVE_DATE: {lineage_event_type} effective_date "
                f"({effective_date}) must be strictly after listed_date ({lst.listed_date})",
                error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
            )
        await uow.listings.delist_listing(
            lst.listing_id,
            effective_date,
            delisting_reason,
            close_active_tickers=True,
            close_active_identifiers=True,
        )
        any_changed = True
        delisted_ids.append(str(lst.listing_id))
        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.LISTING,
                entity_id=lst.listing_id,
                role=AffectedEntityRole.CASCADED,
            )
        )

    (
        casc_changed,
        closed_sec_ids,
        _,
        issuer_cascaded,
        promoted_inst,
    ) = await terminate_instrument_and_cascade_issuer(
        uow,
        inst=pred,
        effective_date=effective_date,
        target_instrument_status=target_instrument_status,
        target_issuer_status=target_issuer_status,
        cascade_issuer=cascade_issuer,
        close_issuer_history=close_issuer_history,
        auto_reelect_primary=auto_reelect_primary,
        promote_instrument_ref=promote_instrument_ref,
        affected=affected,
    )
    any_changed = any_changed or casc_changed

    summary = {
        "predecessor_instrument_id": str(pred.instrument_id),
        "successor_instrument_id": str(succ.instrument_id) if succ is not None else None,
        "successor_created": created_successor,
        "lineage_id": str(edge.lineage_id),
        "event_type": str(lineage_event_type),
        "ratio": str(ratio) if ratio is not None else None,
        "delisted_listing_ids": delisted_ids,
        "closed_security_identifier_ids": closed_sec_ids,
        "issuer_cascaded": issuer_cascaded,
        "promoted_primary_instrument_id": (
            str(promoted_inst.instrument_id) if promoted_inst is not None else None
        ),
    }
    return any_changed, summary, affected, edge.lineage_id


async def apply_spinoff(
    uow: SecurityMasterUnitOfWork,
    event: SpinoffEvent,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    """Apply a non-terminating spin-off, bootstrapping the child entity if needed."""
    parent = await resolve_instrument(uow, event.parent, event.effective_date)
    child: Instrument | None = None
    issuer_ids: set[UUID] = {parent.issuer_id}

    if event.child is not None:
        child = await resolve_instrument(uow, event.child, event.effective_date)
        issuer_ids.add(child.issuer_id)
    else:
        spec_issuer_id = await resolve_successor_spec_issuer_id_for_lock(
            uow, event.child_spec, event.effective_date
        )
        if spec_issuer_id is not None:
            issuer_ids.add(spec_issuer_id)

    await lock_issuers(uow, issuer_ids)

    fresh_parent = await uow.instruments.get_instrument(parent.instrument_id)
    assert fresh_parent is not None
    parent = fresh_parent
    if child is not None:
        fresh_child = await uow.instruments.get_instrument(child.instrument_id)
        assert fresh_child is not None
        child = fresh_child

    affected: list[CorporateActionAffectedEntity] = [
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.INSTRUMENT,
            entity_id=parent.instrument_id,
            role=AffectedEntityRole.PREDECESSOR,
        ),
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.ISSUER,
            entity_id=parent.issuer_id,
            role=AffectedEntityRole.PREDECESSOR,
        ),
    ]

    any_changed = False
    child_created = False
    if child is None:
        assert event.child_spec is not None
        child, child_created, boot_affected = await bootstrap_successor(
            uow, event.child_spec, event.effective_date
        )
        affected.extend(boot_affected)
        any_changed = any_changed or child_created

    affected.append(
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.INSTRUMENT,
            entity_id=child.instrument_id,
            role=AffectedEntityRole.SUCCESSOR,
        )
    )
    affected.append(
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.ISSUER,
            entity_id=child.issuer_id,
            role=AffectedEntityRole.SUCCESSOR,
        )
    )

    edge, edge_created = await append_lineage_edge_idempotent(
        uow,
        predecessor_id=parent.instrument_id,
        successor_id=child.instrument_id,
        event_type=LineageEventType.SPINOFF,
        effective_date=event.effective_date,
        ratio=event.ratio,
        notes=event.notes,
    )
    any_changed = any_changed or edge_created
    affected.append(
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.LINEAGE,
            entity_id=edge.lineage_id,
            role=AffectedEntityRole.CREATED if edge_created else AffectedEntityRole.TARGET,
        )
    )

    summary = {
        "parent_instrument_id": str(parent.instrument_id),
        "child_instrument_id": str(child.instrument_id),
        "child_created": child_created,
        "lineage_id": str(edge.lineage_id),
        "ratio": str(event.ratio) if event.ratio is not None else None,
    }
    return any_changed, summary, affected, edge.lineage_id


async def apply_conversion(
    uow: SecurityMasterUnitOfWork,
    event: ConversionEvent,
) -> tuple[bool, dict[str, Any], list[CorporateActionAffectedEntity], UUID | None]:
    """Apply a share-class or security conversion (terminating or partial)."""
    pred = await resolve_instrument(uow, event.predecessor, event.effective_date)
    succ: Instrument | None = None
    issuer_ids: set[UUID] = {pred.issuer_id}

    if event.successor is not None:
        succ = await resolve_instrument(uow, event.successor, event.effective_date)
        issuer_ids.add(succ.issuer_id)
    else:
        spec_issuer_id = await resolve_successor_spec_issuer_id_for_lock(
            uow, event.successor_spec, event.effective_date
        )
        if spec_issuer_id is not None:
            issuer_ids.add(spec_issuer_id)

    await lock_issuers(uow, issuer_ids)

    fresh_pred = await uow.instruments.get_instrument(pred.instrument_id)
    assert fresh_pred is not None
    pred = fresh_pred
    if succ is not None:
        fresh_succ = await uow.instruments.get_instrument(succ.instrument_id)
        assert fresh_succ is not None
        succ = fresh_succ

    affected: list[CorporateActionAffectedEntity] = [
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.INSTRUMENT,
            entity_id=pred.instrument_id,
            role=AffectedEntityRole.PREDECESSOR,
        ),
    ]

    any_changed = False
    succ_created = False
    if succ is None:
        assert event.successor_spec is not None
        succ, succ_created, boot_affected = await bootstrap_successor(
            uow, event.successor_spec, event.effective_date
        )
        affected.extend(boot_affected)
        any_changed = any_changed or succ_created

    affected.append(
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.INSTRUMENT,
            entity_id=succ.instrument_id,
            role=AffectedEntityRole.SUCCESSOR,
        )
    )

    edge, edge_created = await append_lineage_edge_idempotent(
        uow,
        predecessor_id=pred.instrument_id,
        successor_id=succ.instrument_id,
        event_type=LineageEventType.CONVERSION,
        effective_date=event.effective_date,
        ratio=event.ratio,
        notes=event.notes,
    )
    any_changed = any_changed or edge_created
    affected.append(
        CorporateActionAffectedEntity(
            entity_type=AffectedEntityType.LINEAGE,
            entity_id=edge.lineage_id,
            role=AffectedEntityRole.CREATED if edge_created else AffectedEntityRole.TARGET,
        )
    )

    delisted_ids: list[str] = []
    closed_sec_ids: list[str] = []
    issuer_cascaded = False
    promoted_inst: Instrument | None = None

    if event.terminates_predecessor:
        for lst in await uow.listings.list_by_instrument(pred.instrument_id):
            if lst.status == ListingStatus.DELISTED:
                continue
            if lst.listed_date is not None and event.effective_date <= lst.listed_date:
                raise TemporalValidationError(
                    f"OUT_OF_ORDER_EFFECTIVE_DATE: conversion effective_date "
                    f"({event.effective_date}) must be strictly after listed_date "
                    f"({lst.listed_date})",
                    error_code="OUT_OF_ORDER_EFFECTIVE_DATE",
                )
            await uow.listings.delist_listing(
                lst.listing_id,
                event.effective_date,
                DelistingReason.VOLUNTARY,
                close_active_tickers=True,
                close_active_identifiers=True,
            )
            any_changed = True
            delisted_ids.append(str(lst.listing_id))
            affected.append(
                CorporateActionAffectedEntity(
                    entity_type=AffectedEntityType.LISTING,
                    entity_id=lst.listing_id,
                    role=AffectedEntityRole.CASCADED,
                )
            )

        promote_ref = (
            InstrumentRef(instrument_id=succ.instrument_id)
            if (event.promote_successor_primary and succ.issuer_id == pred.issuer_id)
            else None
        )
        (
            casc_changed,
            closed_sec_ids,
            _,
            issuer_cascaded,
            promoted_inst,
        ) = await terminate_instrument_and_cascade_issuer(
            uow,
            inst=pred,
            effective_date=event.effective_date,
            target_instrument_status=event.predecessor_terminal_status,
            target_issuer_status=IssuerStatus.INACTIVE,
            cascade_issuer=event.cascade_issuer,
            close_issuer_history=event.close_issuer_history,
            auto_reelect_primary=event.auto_reelect_primary,
            promote_instrument_ref=promote_ref,
            affected=affected,
        )
        any_changed = any_changed or casc_changed
    elif event.promote_successor_primary and not succ.is_primary:
        promoted_inst = await uow.instruments.set_primary_instrument(
            succ.issuer_id, succ.instrument_id
        )
        any_changed = True
        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.INSTRUMENT,
                entity_id=succ.instrument_id,
                role=AffectedEntityRole.PROMOTED_PRIMARY,
            )
        )

    summary = {
        "predecessor_instrument_id": str(pred.instrument_id),
        "successor_instrument_id": str(succ.instrument_id),
        "successor_created": succ_created,
        "lineage_id": str(edge.lineage_id),
        "terminates_predecessor": event.terminates_predecessor,
        "ratio": str(event.ratio) if event.ratio is not None else None,
        "delisted_listing_ids": delisted_ids,
        "closed_security_identifier_ids": closed_sec_ids,
        "issuer_cascaded": issuer_cascaded,
        "promoted_primary_instrument_id": (
            str(promoted_inst.instrument_id) if promoted_inst is not None else None
        ),
    }
    return any_changed, summary, affected, edge.lineage_id

