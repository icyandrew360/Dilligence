"""Reconciliation for reference.listing, reference.listing_ticker, and listing_identifier."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from sw.core.audit.enums import QuarantineSeverity, QuarantineStage
from sw.core.audit.models import QuarantineEvent
from sw.security_master.domain.enums import ListingIdentifierType, ListingStatus
from sw.security_master.domain.exceptions import TemporalOverlapError, TemporalValidationError
from sw.security_master.domain.models import (
    Instrument,
    Listing,
    ListingCreate,
    ListingIdentifierTransition,
    ListingTickerCreate,
    ListingTickerTransition,
)
from sw.security_master.ingestion.metrics import IssuerReconcileOutcome
from sw.security_master.ingestion.models import (
    NormalizedInstrument,
    NormalizedIssuer,
    NormalizedListing,
)
from sw.security_master.ingestion.normalization.mic import PRIMARY_MIC_RANK
from sw.security_master.ingestion.persistence.crosswalk_repo import CrosswalkRepository
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork


def select_primary_listing_index(listings: tuple[NormalizedListing, ...]) -> int | None:
    """Deterministically choose the primary listing index for an instrument."""
    if not listings:
        return None

    def _rank(idx: int) -> tuple[int, str, str]:
        lst = listings[idx]
        return (PRIMARY_MIC_RANK.get(lst.exchange, 99), lst.exchange, lst.ticker)

    return min(range(len(listings)), key=_rank)


async def reconcile_listings_for_instrument(
    uow: SecurityMasterUnitOfWork,
    crosswalk: CrosswalkRepository,
    issuer: NormalizedIssuer,
    norm_inst: NormalizedInstrument,
    *,
    instrument: Instrument,
    run_id: UUID,
    as_of_date: date,
    anchor_date: date,
    anchor_provenance: str,
    outcome: IssuerReconcileOutcome,
) -> None:
    """Reconcile all venue listings, active tickers, and FIGI_EXCHANGE identifiers for an instrument."""
    if not norm_inst.listings:
        return

    existing_listings = await uow.listings.list_by_instrument(instrument.instrument_id)
    has_primary_listing = any(lst.is_primary for lst in existing_listings)
    primary_lst_idx = (
        select_primary_listing_index(norm_inst.listings) if not has_primary_listing else None
    )

    for idx, norm_lst in enumerate(norm_inst.listings):
        listing: Listing | None = None

        # 1. Active FIGI_EXCHANGE lookup
        if norm_lst.figi_exchange:
            ident_rows = await uow.listing_identifiers.resolve_listing_by_identifier(
                ListingIdentifierType.FIGI_EXCHANGE,
                norm_lst.figi_exchange,
            )
            active_ident = next((r for r in ident_rows if r.valid_to is None), None)
            if active_ident is not None:
                candidate = await uow.listings.get_listing(active_ident.listing_id)
                if candidate is not None:
                    if candidate.instrument_id != instrument.instrument_id:
                        outcome.quarantine_events.append(
                            QuarantineEvent(
                                source="openfigi",
                                entity_key=f"{issuer.cik}:{norm_lst.figi_exchange}",
                                stage=QuarantineStage.RESOLVE,
                                severity=QuarantineSeverity.ERROR,
                                failure_code="IDENTIFIER_CONFLICT",
                                detail=(
                                    f"FIGI_EXCHANGE {norm_lst.figi_exchange} belongs to "
                                    f"instrument {candidate.instrument_id}, not "
                                    f"{instrument.instrument_id}"
                                ),
                                payload_json={
                                    "cik": issuer.cik,
                                    "figi_exchange": norm_lst.figi_exchange,
                                    "existing_instrument_id": str(candidate.instrument_id),
                                    "incoming_instrument_id": str(instrument.instrument_id),
                                },
                            )
                        )
                        continue
                    listing = candidate

        # 2. Existing listing on (instrument_id, exchange) holding active ticker
        if listing is None:
            found_listing = await uow.listings.find_active_by_issuer_exchange_ticker(
                instrument.issuer_id,
                norm_lst.exchange,
                norm_lst.ticker,
            )
            if found_listing is not None and found_listing.instrument_id == instrument.instrument_id:
                listing = found_listing

        # 3. Crosswalk fallback on (instrument_id, operating_mic)
        listing_ext_key = f"{instrument.instrument_id}:{norm_lst.exchange}"
        if listing is None:
            mapped_lst = await crosswalk.get_entity_map(
                source="sec_edgar",
                entity_type="listing",
                external_key=listing_ext_key,
            )
            if mapped_lst is not None:
                candidate_mapped = await uow.listings.get_listing(mapped_lst.internal_id)
                if candidate_mapped is not None and candidate_mapped.status == ListingStatus.DELISTED:
                    # Prefer a newer active listing on the same venue if relisted after transfer.
                    active_same_venue = [
                        lst
                        for lst in existing_listings
                        if lst.exchange == norm_lst.exchange and lst.status != ListingStatus.DELISTED
                    ]
                    listing = (
                        active_same_venue[0] if len(active_same_venue) == 1 else candidate_mapped
                    )
                else:
                    listing = candidate_mapped

        # 4. Existing listing on the same instrument + exchange (e.g. manually seeded)
        if listing is None:
            same_venue = [lst for lst in existing_listings if lst.exchange == norm_lst.exchange]
            active_same_venue = [lst for lst in same_venue if lst.status != ListingStatus.DELISTED]
            if len(active_same_venue) == 1:
                listing = active_same_venue[0]
            elif len(same_venue) == 1:
                listing = same_venue[0]

        # Guardrail (Story 6 coexistence): never reopen tickers/identifiers on delisted listings.
        if listing is not None and listing.status == ListingStatus.DELISTED:
            outcome.quarantine_events.append(
                QuarantineEvent(
                    source="sec_edgar",
                    entity_key=f"{issuer.cik}:{listing.exchange}:{norm_lst.ticker}",
                    stage=QuarantineStage.MONITOR,
                    severity=QuarantineSeverity.WARNING,
                    failure_code="TERMINAL_ENTITY_OBSERVED_IN_SNAPSHOT",
                    detail=(
                        f"Matched listing {listing.listing_id} ({listing.exchange}) is delisted "
                        f"(delisted_date={listing.delisted_date}); skipping snapshot mutations"
                    ),
                    payload_json={
                        "cik": issuer.cik,
                        "listing_id": str(listing.listing_id),
                        "exchange": listing.exchange,
                        "ticker": norm_lst.ticker,
                        "delisted_date": (
                            listing.delisted_date.isoformat() if listing.delisted_date else None
                        ),
                    },
                )
            )
            continue

        listing_is_new = False
        if listing is None:
            should_be_primary = not has_primary_listing and idx == primary_lst_idx
            listing = await uow.listings.create_listing(
                ListingCreate(
                    instrument_id=instrument.instrument_id,
                    exchange=norm_lst.exchange,
                    currency=norm_lst.currency,
                    is_primary=should_be_primary,
                    listed_date=anchor_date,
                )
            )
            listing_is_new = True
            outcome.listings_created += 1
            if listing.is_primary:
                has_primary_listing = True
            existing_listings.append(listing)

        await crosswalk.upsert_entity_map(
            source="sec_edgar",
            entity_type="listing",
            external_key=listing_ext_key,
            internal_id=listing.listing_id,
            run_id=run_id,
            metadata_json=(
                {"date_anchor_provenance": anchor_provenance} if listing_is_new else None
            ),
        )

        # Reconcile listing_ticker with savepoint collision isolation
        await _reconcile_listing_ticker(
            uow,
            issuer,
            listing=listing,
            incoming_ticker=norm_lst.ticker,
            as_of_date=as_of_date,
            initial_valid_from=anchor_date if listing_is_new else as_of_date,
            outcome=outcome,
        )

        # Reconcile FIGI_EXCHANGE on listing_identifier
        if norm_lst.figi_exchange:
            await _reconcile_listing_figi_exchange(
                uow,
                issuer,
                listing=listing,
                figi_exchange=norm_lst.figi_exchange,
                as_of_date=as_of_date,
                initial_valid_from=anchor_date if listing_is_new else as_of_date,
                outcome=outcome,
            )


async def _reconcile_listing_ticker(
    uow: SecurityMasterUnitOfWork,
    issuer: NormalizedIssuer,
    *,
    listing: Listing,
    incoming_ticker: str,
    as_of_date: date,
    initial_valid_from: date,
    outcome: IssuerReconcileOutcome,
) -> None:
    active_ticker = await uow.listings.get_active_ticker(listing.listing_id)
    if active_ticker is not None and active_ticker.ticker == incoming_ticker:
        return

    if active_ticker is not None and as_of_date <= active_ticker.valid_from:
        outcome.quarantine_events.append(
            QuarantineEvent(
                source="sec_edgar",
                entity_key=f"{issuer.cik}:{listing.exchange}:{incoming_ticker}",
                stage=QuarantineStage.PERSIST,
                severity=QuarantineSeverity.WARNING,
                failure_code="SAME_DAY_TRANSITION_CONFLICT",
                detail=(
                    f"Cannot transition ticker on listing {listing.listing_id} on "
                    f"{as_of_date} <= active valid_from {active_ticker.valid_from}"
                ),
                payload_json={
                    "cik": issuer.cik,
                    "listing_id": str(listing.listing_id),
                    "active_ticker": active_ticker.ticker,
                    "incoming_ticker": incoming_ticker,
                    "active_valid_from": active_ticker.valid_from.isoformat(),
                },
            )
        )
        return

    try:
        async with uow.savepoint():
            if active_ticker is None:
                await uow.listings.add_listing_ticker(
                    ListingTickerCreate(
                        listing_id=listing.listing_id,
                        ticker=incoming_ticker,
                        valid_from=initial_valid_from,
                    )
                )
            else:
                res = await uow.listings.transition_listing_ticker(
                    listing.listing_id,
                    ListingTickerTransition(
                        ticker=incoming_ticker,
                        effective_date=as_of_date,
                    ),
                )
                if res.changed:
                    outcome.tickers_transitioned += 1
    except (TemporalOverlapError, TemporalValidationError) as exc:
        conflicting = await uow.listings.resolve_by_ticker(
            incoming_ticker,
            exchange=listing.exchange,
        )
        conflict_ids = [
            str(r.listing_id) for r in conflicting if r.listing_id != listing.listing_id
        ]
        outcome.quarantine_events.append(
            QuarantineEvent(
                source="sec_edgar",
                entity_key=f"{issuer.cik}:{listing.exchange}:{incoming_ticker}",
                stage=QuarantineStage.PERSIST,
                severity=QuarantineSeverity.ERROR,
                failure_code="TICKER_CONFLICT",
                detail=(
                    f"Ticker collision for ({listing.exchange}, {incoming_ticker}) on "
                    f"listing {listing.listing_id}: {exc}"
                ),
                payload_json={
                    "cik": issuer.cik,
                    "listing_id": str(listing.listing_id),
                    "conflicting_listing_ids": conflict_ids,
                    "exchange": listing.exchange,
                    "ticker": incoming_ticker,
                },
            )
        )


async def _reconcile_listing_figi_exchange(
    uow: SecurityMasterUnitOfWork,
    issuer: NormalizedIssuer,
    *,
    listing: Listing,
    figi_exchange: str,
    as_of_date: date,
    initial_valid_from: date,
    outcome: IssuerReconcileOutcome,
) -> None:
    existing = await uow.listing_identifiers.list_listing_identifiers(
        listing.listing_id,
        identifier_type=ListingIdentifierType.FIGI_EXCHANGE,
    )
    active = next((r for r in existing if r.valid_to is None), None)
    if active is not None and active.identifier_value == figi_exchange:
        return

    if active is not None and as_of_date <= active.valid_from:
        outcome.quarantine_events.append(
            QuarantineEvent(
                source="openfigi",
                entity_key=f"{issuer.cik}:{figi_exchange}",
                stage=QuarantineStage.PERSIST,
                severity=QuarantineSeverity.WARNING,
                failure_code="SAME_DAY_TRANSITION_CONFLICT",
                detail=(
                    f"Cannot transition FIGI_EXCHANGE on listing {listing.listing_id} "
                    f"on {as_of_date} <= active valid_from {active.valid_from}"
                ),
                payload_json={
                    "cik": issuer.cik,
                    "listing_id": str(listing.listing_id),
                    "active_figi_exchange": active.identifier_value,
                    "incoming_figi_exchange": figi_exchange,
                },
            )
        )
        return

    effective_date = initial_valid_from if active is None else as_of_date
    try:
        async with uow.savepoint():
            res = await uow.listing_identifiers.transition_listing_identifier(
                listing.listing_id,
                ListingIdentifierTransition(
                    identifier_type=ListingIdentifierType.FIGI_EXCHANGE,
                    identifier_value=figi_exchange,
                    effective_date=effective_date,
                ),
            )
            if res.changed:
                outcome.identifiers_added += 1
    except (TemporalOverlapError, TemporalValidationError) as exc:
        outcome.quarantine_events.append(
            QuarantineEvent(
                source="openfigi",
                entity_key=f"{issuer.cik}:{figi_exchange}",
                stage=QuarantineStage.PERSIST,
                severity=QuarantineSeverity.ERROR,
                failure_code="IDENTIFIER_CONFLICT",
                detail=(
                    f"FIGI_EXCHANGE conflict ({figi_exchange}) on listing "
                    f"{listing.listing_id}: {exc}"
                ),
                payload_json={
                    "cik": issuer.cik,
                    "listing_id": str(listing.listing_id),
                    "figi_exchange": figi_exchange,
                },
            )
        )
