"""Shared corporate-action lifecycle helpers (cascades, primary re-election, bootstrap, lineage)."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from sw.security_master.domain.enums import (
    AffectedEntityRole,
    AffectedEntityType,
    InstrumentStatus,
    IssuerStatus,
    LineageEventType,
    ListingStatus,
)
from sw.security_master.domain.exceptions import (
    DomainConstraintError,
    DuplicateEntityError,
    TemporalValidationError,
)
from sw.security_master.domain.models.corporate_action import (
    CorporateActionAffectedEntity,
    InstrumentRef,
    ListingRef,
    SuccessorEntitySpec,
)
from sw.security_master.domain.models.identifier import (
    ListingIdentifierCreate,
    SecurityIdentifierCreate,
)
from sw.security_master.domain.models.instrument import (
    Instrument,
    InstrumentCreate,
    InstrumentUpdate,
)
from sw.security_master.domain.models.issuer import (
    Issuer,
    IssuerHistoryInput,
    IssuerUpdate,
)
from sw.security_master.domain.models.lineage import (
    InstrumentLineage,
    InstrumentLineageCreate,
)
from sw.security_master.domain.models.listing import Listing, ListingCreate
from sw.security_master.domain.policies.rankings import (
    PRIMARY_MIC_RANK,
    SECURITY_TYPE_PRIMARY_RANK,
)
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.services.corporate_actions.resolvers import (
    resolve_instrument,
    resolve_issuer,
    resolve_listing,
)

TERMINAL_INSTRUMENT_STATUSES = frozenset(
    {
        InstrumentStatus.DELISTED,
        InstrumentStatus.MERGED,
        InstrumentStatus.BANKRUPT,
        InstrumentStatus.MATURED,
    }
)


def dedupe_affected(
    items: Sequence[CorporateActionAffectedEntity],
) -> tuple[CorporateActionAffectedEntity, ...]:
    """Deduplicate affected-entity audit records while preserving insertion order."""
    return tuple(dict.fromkeys(items))


async def resolve_successor_spec_issuer_id_for_lock(
    uow: SecurityMasterUnitOfWork,
    spec: SuccessorEntitySpec | None,
    effective_date: date,
) -> UUID | None:
    """Resolve an existing issuer ID referenced or adopted by a SuccessorEntitySpec before locking."""
    if spec is None:
        return None
    if spec.issuer is not None:
        issuer = await resolve_issuer(uow, spec.issuer, effective_date)
        return issuer.issuer_id
    if spec.new_issuer is not None and spec.new_issuer.cik is not None:
        rows = await uow.issuers.find_by_cik(spec.new_issuer.cik)
        if rows:
            return rows[0].issuer_id
    return None


async def terminate_instrument_and_cascade_issuer(
    uow: SecurityMasterUnitOfWork,
    *,
    inst: Instrument,
    effective_date: date,
    target_instrument_status: InstrumentStatus,
    target_issuer_status: IssuerStatus,
    cascade_issuer: bool,
    close_issuer_history: bool,
    auto_reelect_primary: bool,
    promote_instrument_ref: InstrumentRef | None,
    affected: list[CorporateActionAffectedEntity],
) -> tuple[bool, list[str], bool, bool, Instrument | None]:
    """Close security identifiers, mark instrument terminal, and cascade primary/issuer status."""
    any_changed = False
    fresh_inst = await uow.instruments.get_instrument(inst.instrument_id)
    assert fresh_inst is not None

    closed_rows = await uow.security_identifiers.close_all_active_security_identifiers(
        fresh_inst.instrument_id, effective_date
    )
    if closed_rows:
        any_changed = True
    closed_sec_ids = [str(r.identifier_id) for r in closed_rows]

    was_primary = fresh_inst.is_primary
    inst_patch: dict[str, Any] = {}
    if fresh_inst.status != target_instrument_status:
        inst_patch["status"] = target_instrument_status
    if fresh_inst.is_primary:
        inst_patch["is_primary"] = False
    instrument_cascaded = False
    if inst_patch:
        await uow.instruments.update_instrument(
            fresh_inst.instrument_id, InstrumentUpdate(**inst_patch)
        )
        any_changed = True
        instrument_cascaded = True

    remaining_active = await uow.instruments.list_active_by_issuer(fresh_inst.issuer_id)
    promoted_inst: Instrument | None = None
    issuer_cascaded = False

    if remaining_active:
        if was_primary or promote_instrument_ref is not None:
            promoted_inst = await reelect_primary_instrument(
                uow,
                fresh_inst.issuer_id,
                effective_date=effective_date,
                promote_ref=promote_instrument_ref,
                auto_reelect=auto_reelect_primary,
            )
            if promoted_inst is not None:
                any_changed = True
                affected.append(
                    CorporateActionAffectedEntity(
                        entity_type=AffectedEntityType.INSTRUMENT,
                        entity_id=promoted_inst.instrument_id,
                        role=AffectedEntityRole.PROMOTED_PRIMARY,
                    )
                )
    elif cascade_issuer:
        issuer = await uow.issuers.get_issuer(fresh_inst.issuer_id)
        assert issuer is not None
        if issuer.status != target_issuer_status:
            await uow.issuers.update_issuer(
                issuer.issuer_id, IssuerUpdate(status=target_issuer_status)
            )
            any_changed = True
            issuer_cascaded = True
            affected.append(
                CorporateActionAffectedEntity(
                    entity_type=AffectedEntityType.ISSUER,
                    entity_id=issuer.issuer_id,
                    role=AffectedEntityRole.CASCADED,
                )
            )
        if close_issuer_history:
            active_hist = await uow.issuers.get_active_issuer_history(issuer.issuer_id)
            if active_hist is not None:
                await uow.issuers.close_active_issuer_history(
                    issuer.issuer_id, effective_date
                )
                any_changed = True

    return any_changed, closed_sec_ids, instrument_cascaded, issuer_cascaded, promoted_inst


async def reelect_primary_listing(
    uow: SecurityMasterUnitOfWork,
    instrument_id: UUID,
    *,
    effective_date: date,
    promote_ref: ListingRef | None,
    auto_reelect: bool,
    exclude_listing_id: UUID | None = None,
) -> Listing | None:
    """Promote an explicit or deterministically highest-ranked active listing to primary."""
    if promote_ref is not None:
        target = await resolve_listing(uow, promote_ref, effective_date)
        if target.instrument_id != instrument_id:
            raise DomainConstraintError(
                f"promote_listing {target.listing_id} does not belong to instrument {instrument_id}"
            )
        if target.status != ListingStatus.ACTIVE:
            raise DomainConstraintError(
                f"promote_listing {target.listing_id} is not active (status={target.status})"
            )
        if target.is_primary:
            return None
        return await uow.listings.set_primary_listing(instrument_id, target.listing_id)

    if not auto_reelect:
        return None

    active = await uow.listings.list_active_by_instrument(instrument_id)
    if not active or any(lst.is_primary for lst in active):
        return None
    candidates = [lst for lst in active if lst.listing_id != exclude_listing_id]
    if not candidates:
        return None
    winner = min(
        candidates,
        key=lambda lst: (
            PRIMARY_MIC_RANK.get(lst.exchange, 99),
            lst.listed_date or date.max,
            lst.exchange,
            str(lst.listing_id),
        ),
    )
    return await uow.listings.set_primary_listing(instrument_id, winner.listing_id)


async def reelect_primary_instrument(
    uow: SecurityMasterUnitOfWork,
    issuer_id: UUID,
    *,
    effective_date: date,
    promote_ref: InstrumentRef | None,
    auto_reelect: bool,
) -> Instrument | None:
    """Promote an explicit or deterministically highest-ranked active instrument to primary."""
    if promote_ref is not None:
        target = await resolve_instrument(uow, promote_ref, effective_date)
        if target.issuer_id != issuer_id:
            raise DomainConstraintError(
                f"promote_instrument {target.instrument_id} does not belong to issuer {issuer_id}"
            )
        if target.status != InstrumentStatus.ACTIVE:
            raise DomainConstraintError(
                f"promote_instrument {target.instrument_id} is not active "
                f"(status={target.status})"
            )
        if target.is_primary:
            return None
        return await uow.instruments.set_primary_instrument(issuer_id, target.instrument_id)

    if not auto_reelect:
        return None

    active = await uow.instruments.list_active_by_issuer(issuer_id)
    if not active or any(i.is_primary for i in active):
        return None
    winner = min(
        active,
        key=lambda i: (
            SECURITY_TYPE_PRIMARY_RANK.get(i.security_type, 99),
            (i.share_class or "").upper(),
            i.created_at,
            str(i.instrument_id),
        ),
    )
    return await uow.instruments.set_primary_instrument(issuer_id, winner.instrument_id)


async def bootstrap_successor(
    uow: SecurityMasterUnitOfWork,
    spec: SuccessorEntitySpec,
    effective_date: date,
) -> tuple[Instrument, bool, list[CorporateActionAffectedEntity]]:
    """Idempotently resolve or create a successor/spinoff issuer, instrument, and listings."""
    affected: list[CorporateActionAffectedEntity] = []
    created_any = False

    if spec.issuer is not None:
        issuer = await resolve_issuer(uow, spec.issuer, effective_date)
    else:
        assert spec.new_issuer is not None
        existing_issuer: Issuer | None = None
        if spec.new_issuer.cik is not None:
            hist_rows = await uow.issuers.find_by_cik(spec.new_issuer.cik)
            if hist_rows:
                existing_issuer = await uow.issuers.get_issuer(hist_rows[0].issuer_id)
        if existing_issuer is not None:
            issuer = existing_issuer
        else:
            issuer, _ = await uow.issuers.create_issuer_with_history(
                IssuerHistoryInput(
                    legal_name=spec.new_issuer.legal_name,
                    cik=spec.new_issuer.cik,
                    country=spec.new_issuer.country,
                    valid_from=effective_date,
                )
            )
            created_any = True
            affected.append(
                CorporateActionAffectedEntity(
                    entity_type=AffectedEntityType.ISSUER,
                    entity_id=issuer.issuer_id,
                    role=AffectedEntityRole.CREATED,
                )
            )

    # Idempotently adopt an existing matching instrument (supports merger-of-equals)
    instrument: Instrument | None = None
    if spec.share_class_figi is not None:
        instrument = await uow.instruments.get_by_share_class_figi(spec.share_class_figi)
    if instrument is None:
        for id_spec in spec.security_identifiers:
            rows = await uow.security_identifiers.resolve_instrument_by_identifier(
                id_spec.identifier_type,
                id_spec.identifier_value,
                as_of=effective_date,
            )
            if rows:
                instrument = await uow.instruments.get_instrument(rows[0].instrument_id)
                break

    if instrument is None:
        existing_issuer_insts = await uow.instruments.list_by_issuer(issuer.issuer_id)
        has_primary = any(i.is_primary for i in existing_issuer_insts)
        instrument = await uow.instruments.create_instrument(
            InstrumentCreate(
                issuer_id=issuer.issuer_id,
                security_type=spec.security_type,
                share_class=spec.share_class,
                share_class_figi=spec.share_class_figi,
                is_primary=spec.is_primary and not has_primary,
            )
        )
        created_any = True
        affected.append(
            CorporateActionAffectedEntity(
                entity_type=AffectedEntityType.INSTRUMENT,
                entity_id=instrument.instrument_id,
                role=AffectedEntityRole.CREATED,
            )
        )

    for id_spec in spec.security_identifiers:
        existing_ids = await uow.security_identifiers.list_security_identifiers(
            instrument.instrument_id,
            identifier_type=id_spec.identifier_type,
        )
        if not any(
            r.identifier_value == id_spec.identifier_value and r.valid_to is None
            for r in existing_ids
        ):
            await uow.security_identifiers.add_security_identifier(
                SecurityIdentifierCreate(
                    instrument_id=instrument.instrument_id,
                    identifier_type=id_spec.identifier_type,
                    identifier_value=id_spec.identifier_value,
                    valid_from=effective_date,
                )
            )
            created_any = True

    existing_listings = await uow.listings.list_by_instrument(instrument.instrument_id)
    has_primary_listing = any(lst.is_primary for lst in existing_listings)
    for lst_spec in spec.listings:
        matched_lst = next(
            (
                lst
                for lst in existing_listings
                if lst.exchange == lst_spec.exchange and lst.status != ListingStatus.DELISTED
            ),
            None,
        )
        if matched_lst is None:
            make_primary = lst_spec.is_primary and not has_primary_listing
            created_lst, _ = await uow.listings.create_listing_with_ticker(
                ListingCreate(
                    instrument_id=instrument.instrument_id,
                    exchange=lst_spec.exchange,
                    currency=lst_spec.currency,
                    is_primary=make_primary,
                    listed_date=effective_date,
                ),
                lst_spec.ticker,
                valid_from=effective_date,
            )
            if created_lst.is_primary:
                has_primary_listing = True
            existing_listings.append(created_lst)
            created_any = True
            affected.append(
                CorporateActionAffectedEntity(
                    entity_type=AffectedEntityType.LISTING,
                    entity_id=created_lst.listing_id,
                    role=AffectedEntityRole.CREATED,
                )
            )
            matched_lst = created_lst

        for li_spec in lst_spec.identifiers:
            existing_li = await uow.listing_identifiers.list_listing_identifiers(
                matched_lst.listing_id,
                identifier_type=li_spec.identifier_type,
            )
            if not any(
                r.identifier_value == li_spec.identifier_value and r.valid_to is None
                for r in existing_li
            ):
                await uow.listing_identifiers.add_listing_identifier(
                    ListingIdentifierCreate(
                        listing_id=matched_lst.listing_id,
                        identifier_type=li_spec.identifier_type,
                        identifier_value=li_spec.identifier_value,
                        valid_from=effective_date,
                    )
                )
                created_any = True

    return instrument, created_any, affected


async def append_lineage_edge_idempotent(
    uow: SecurityMasterUnitOfWork,
    *,
    predecessor_id: UUID,
    successor_id: UUID | None,
    event_type: LineageEventType,
    effective_date: date,
    ratio: Decimal | None,
    notes: str | None,
) -> tuple[InstrumentLineage, bool]:
    """Idempotently create an instrument_lineage edge with full date-agnostic DAG cycle protection."""
    if successor_id is not None and predecessor_id == successor_id:
        raise DomainConstraintError(
            "predecessor_instrument_id and successor_instrument_id must be distinct"
        )

    existing = await uow.lineage.find_natural_edge(
        predecessor_id, successor_id, event_type, effective_date
    )
    if existing is not None:
        if existing.ratio != ratio:
            raise DuplicateEntityError(
                f"LINEAGE_RATIO_CONFLICT: lineage edge ({predecessor_id} -> {successor_id}, "
                f"{event_type}, {effective_date}) already exists with ratio={existing.ratio}, "
                f"incoming ratio={ratio}",
                error_code="LINEAGE_RATIO_CONFLICT",
            )
        return existing, False

    if successor_id is not None and await uow.lineage.has_directed_path(
        successor_id, predecessor_id
    ):
        raise TemporalValidationError(
            f"LINEAGE_CYCLE_DETECTED: appending {predecessor_id} -> {successor_id} "
            "would introduce a cycle in reference.instrument_lineage",
            error_code="LINEAGE_CYCLE_DETECTED",
        )

    created = await uow.lineage.create_lineage_edge(
        InstrumentLineageCreate(
            predecessor_instrument_id=predecessor_id,
            successor_instrument_id=successor_id,
            event_type=event_type,
            effective_date=effective_date,
            ratio=ratio,
            notes=notes,
        )
    )
    return created, True

