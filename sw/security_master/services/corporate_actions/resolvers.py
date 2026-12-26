"""Point-in-time target entity resolution and issuer advisory locking for corporate actions."""

from __future__ import annotations

from datetime import date, timedelta
from uuid import UUID

from sw.security_master.domain.enums import InstrumentStatus, ListingStatus
from sw.security_master.domain.exceptions import (
    AmbiguousResolutionError,
    EntityNotFoundError,
)
from sw.security_master.domain.models.base import normalize_code
from sw.security_master.domain.models.corporate_action import (
    InstrumentRef,
    IssuerRef,
    ListingRef,
)
from sw.security_master.domain.models.instrument import Instrument
from sw.security_master.domain.models.issuer import Issuer, canonicalize_cik
from sw.security_master.domain.models.listing import Listing
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork


async def lock_issuers(
    uow: SecurityMasterUnitOfWork,
    issuer_ids: set[UUID],
) -> None:
    """Acquire deterministic transaction-scoped advisory locks across issuers and Story 5 CIKs.

    Locking all known historical CIKs (canonicalized to 10-digit zero-padded form) ensures
    serialization with Story 5's ``sec_edgar:cik:<cik>`` lock even when ``issuer_history`` has
    been closed or stored unpadded.
    """
    if not issuer_ids:
        return
    sorted_ids = sorted(issuer_ids, key=str)
    lock_keys: list[str] = [f"lifecycle:issuer:{iid}" for iid in sorted_ids]

    ciks: set[str] = set()
    for iid in sorted_ids:
        history_rows = await uow.issuers.list_issuer_history(iid)
        for row in history_rows:
            if row.cik:
                ciks.add(canonicalize_cik(row.cik))
    lock_keys.extend(f"sec_edgar:cik:{cik}" for cik in sorted(ciks))

    async with uow.connection.cursor() as cur:
        for key in sorted(lock_keys):
            await cur.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                (key,),
            )


async def resolve_issuer(
    uow: SecurityMasterUnitOfWork,
    ref: IssuerRef,
    effective_date: date,
) -> Issuer:
    """Resolve an IssuerRef by UUID or point-in-time SEC CIK."""
    if ref.issuer_id is not None:
        issuer = await uow.issuers.get_issuer(ref.issuer_id)
        if issuer is None:
            raise EntityNotFoundError(f"Issuer {ref.issuer_id} not found")
        return issuer

    assert ref.cik is not None
    lookup_date = effective_date - timedelta(days=1)
    rows = await uow.issuers.find_by_cik(ref.cik, as_of=lookup_date)
    if not rows:
        rows = await uow.issuers.find_by_cik(ref.cik, as_of=effective_date)
    if not rows:
        rows = await uow.issuers.find_by_cik(ref.cik)

    unique_ids = list(dict.fromkeys(r.issuer_id for r in rows))
    if not unique_ids:
        raise EntityNotFoundError(f"Issuer with CIK '{ref.cik}' not found")
    if len(unique_ids) > 1:
        raise AmbiguousResolutionError(
            f"CIK '{ref.cik}' matched multiple issuers on {lookup_date}",
            matches=rows,
        )
    issuer = await uow.issuers.get_issuer(unique_ids[0])
    if issuer is None:
        raise EntityNotFoundError(f"Issuer {unique_ids[0]} not found")
    return issuer


async def resolve_instrument(
    uow: SecurityMasterUnitOfWork,
    ref: InstrumentRef,
    effective_date: date,
    *,
    prefer_effective_date: bool = False,
) -> Instrument:
    """Resolve an InstrumentRef by UUID, Share Class FIGI, security identifier, or CIK."""
    if ref.instrument_id is not None:
        inst = await uow.instruments.get_instrument(ref.instrument_id)
        if inst is None:
            raise EntityNotFoundError(f"Instrument {ref.instrument_id} not found")
        return inst

    if ref.share_class_figi is not None:
        inst = await uow.instruments.get_by_share_class_figi(ref.share_class_figi)
        if inst is None:
            raise EntityNotFoundError(
                f"Instrument with share_class_figi '{ref.share_class_figi}' not found"
            )
        return inst

    lookup_date = effective_date - timedelta(days=1)
    probe_dates = (effective_date, lookup_date) if prefer_effective_date else (lookup_date, effective_date)

    if ref.identifier_type is not None and ref.identifier_value is not None:
        rows = []
        used_date = probe_dates[0]
        for probe in probe_dates:
            rows = await uow.identifiers.resolve_instrument_by_identifier(
                ref.identifier_type,
                ref.identifier_value,
                as_of=probe,
            )
            if rows:
                used_date = probe
                break
        unique_ids = list(dict.fromkeys(r.instrument_id for r in rows))
        if not unique_ids:
            raise EntityNotFoundError(
                f"Instrument with {ref.identifier_type}='{ref.identifier_value}' "
                f"not found as of {used_date}"
            )
        if len(unique_ids) > 1:
            raise AmbiguousResolutionError(
                f"Identifier {ref.identifier_type}='{ref.identifier_value}' matched "
                f"multiple instruments as of {used_date}",
                matches=rows,
            )
        inst = await uow.instruments.get_instrument(unique_ids[0])
        if inst is None:
            raise EntityNotFoundError(f"Instrument {unique_ids[0]} not found")
        return inst

    assert ref.cik is not None
    issuer = await resolve_issuer(uow, IssuerRef(cik=ref.cik), effective_date)
    candidates = await uow.instruments.list_by_issuer(issuer.issuer_id)
    if ref.security_type is not None:
        candidates = [c for c in candidates if c.security_type == ref.security_type]
    if ref.share_class is not None:
        norm_sc = normalize_code(ref.share_class)
        candidates = [
            c
            for c in candidates
            if c.share_class is not None and normalize_code(c.share_class) == norm_sc
        ]

    if not candidates:
        raise EntityNotFoundError(
            f"No instrument found for CIK '{ref.cik}' matching requested filters"
        )
    if len(candidates) == 1:
        return candidates[0]

    active_candidates = [c for c in candidates if c.status == InstrumentStatus.ACTIVE]
    if len(active_candidates) == 1:
        return active_candidates[0]
    primaries = [c for c in (active_candidates or candidates) if c.is_primary]
    if len(primaries) == 1 and ref.security_type is None and ref.share_class is None:
        return primaries[0]

    raise AmbiguousResolutionError(
        f"CIK '{ref.cik}' matched {len(candidates)} instruments; specify security_type, "
        "share_class, share_class_figi, or instrument_id",
        matches=candidates,
    )


async def resolve_listing(
    uow: SecurityMasterUnitOfWork,
    ref: ListingRef,
    effective_date: date,
    *,
    prefer_effective_date: bool = False,
) -> Listing:
    """Resolve a ListingRef by UUID, (exchange, ticker), listing identifier, or (instrument, exchange).

    When ``prefer_effective_date=True`` (used for Phase 50 maintenance events such as primary and
    status updates), active mappings on ``effective_date`` take precedence over ``effective_date - 1``
    so same-day ticker reuse resolves the newly active listing rather than a delisted predecessor.
    """
    if ref.listing_id is not None:
        lst = await uow.listings.get_listing(ref.listing_id)
        if lst is None:
            raise EntityNotFoundError(f"Listing {ref.listing_id} not found")
        return lst

    lookup_date = effective_date - timedelta(days=1)
    probe_dates = (effective_date, lookup_date) if prefer_effective_date else (lookup_date, effective_date)

    if ref.exchange is not None and ref.ticker is not None:
        listings: list[Listing] = []
        used_date = probe_dates[0]
        for probe in probe_dates:
            ticker_rows = await uow.listings.resolve_by_ticker(
                ref.ticker,
                exchange=ref.exchange,
                as_of=probe,
            )
            matched: list[Listing] = []
            seen: set[UUID] = set()
            for tr in ticker_rows:
                if tr.listing_id in seen:
                    continue
                seen.add(tr.listing_id)
                candidate = await uow.listings.get_listing(tr.listing_id)
                if candidate is not None and (
                    candidate.delisted_date is None or probe < candidate.delisted_date
                ):
                    matched.append(candidate)
            if matched:
                listings = matched
                used_date = probe
                break

        if not listings:
            raise EntityNotFoundError(
                f"Listing ({ref.exchange}, {ref.ticker}) not found as of {used_date}"
            )
        if len(listings) > 1:
            raise AmbiguousResolutionError(
                f"Listing ({ref.exchange}, {ref.ticker}) matched multiple listings",
                matches=listings,
            )
        return listings[0]

    if ref.identifier_type is not None and ref.identifier_value is not None:
        ident_rows = []
        used_date = probe_dates[0]
        for probe in probe_dates:
            ident_rows = await uow.identifiers.resolve_listing_by_identifier(
                ref.identifier_type,
                ref.identifier_value,
                as_of=probe,
            )
            if ident_rows:
                used_date = probe
                break
        unique_ids = list(dict.fromkeys(r.listing_id for r in ident_rows))
        if not unique_ids:
            raise EntityNotFoundError(
                f"Listing with {ref.identifier_type}='{ref.identifier_value}' "
                f"not found as of {used_date}"
            )
        if len(unique_ids) > 1:
            raise AmbiguousResolutionError(
                f"Listing identifier {ref.identifier_type}='{ref.identifier_value}' "
                "matched multiple listings",
                matches=ident_rows,
            )
        lst = await uow.listings.get_listing(unique_ids[0])
        if lst is None:
            raise EntityNotFoundError(f"Listing {unique_ids[0]} not found")
        return lst

    assert ref.instrument is not None and ref.exchange is not None
    inst = await resolve_instrument(
        uow,
        ref.instrument,
        effective_date,
        prefer_effective_date=prefer_effective_date,
    )
    venue_listings = [
        lst
        for lst in await uow.listings.list_by_instrument(inst.instrument_id)
        if lst.exchange == ref.exchange
    ]
    if not venue_listings:
        raise EntityNotFoundError(
            f"No listing on exchange '{ref.exchange}' for instrument {inst.instrument_id}"
        )
    active_venue = [lst for lst in venue_listings if lst.status != ListingStatus.DELISTED]
    if len(active_venue) == 1:
        return active_venue[0]
    if len(venue_listings) == 1:
        return venue_listings[0]
    raise AmbiguousResolutionError(
        f"Multiple listings on exchange '{ref.exchange}' for instrument {inst.instrument_id}",
        matches=active_venue or venue_listings,
    )

