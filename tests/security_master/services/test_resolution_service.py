"""Integration tests for ResolutionService (PIT tickers, identifiers, CIKs, batch lookups)."""

from __future__ import annotations

from datetime import date

import pytest

from sw.core.database.postgres import PostgresClient
from sw.security_master.application import (
    IdentifierLookupKey,
    ResolutionService,
    TickerLookupKey,
)
from sw.security_master.domain.enums import (
    DelistingReason,
    ListingIdentifierType,
    ResolutionIdentifierType,
    SecurityIdentifierType,
    SecurityType,
)
from sw.security_master.domain.exceptions import AmbiguousResolutionError
from sw.security_master.domain.models import (
    InstrumentCreate,
    IssuerHistoryInput,
    IssuerHistoryTransition,
    ListingCreate,
    ListingIdentifierCreate,
    ListingIdentifierTransition,
    ListingTickerCreate,
    ListingTickerTransition,
    SecurityIdentifierCreate,
    SecurityIdentifierTransition,
)
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork


async def test_symbol_change_fb_to_meta_and_same_day_reuse(
    uow: SecurityMasterUnitOfWork,
    resolution_svc: ResolutionService,
) -> None:
    meta_issuer, _ = await uow.issuers.create_issuer_with_history(
        IssuerHistoryInput(
            legal_name="Facebook, Inc.",
            cik="0001326801",
            country="US",
            valid_from=date(2012, 5, 18),
        )
    )
    await uow.issuers.transition_issuer_history(
        meta_issuer.issuer_id,
        IssuerHistoryTransition(
            legal_name="Meta Platforms, Inc.",
            cik="0001326801",
            country="US",
            effective_date=date(2021, 10, 28),
        ),
    )
    meta_inst = await uow.instruments.create_instrument(
        InstrumentCreate(
            issuer_id=meta_issuer.issuer_id,
            security_type=SecurityType.COMMON_STOCK,
            share_class="Class A",
            share_class_figi="BBG001SQC6F8",
            is_primary=True,
        )
    )
    meta_listing, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=meta_inst.instrument_id,
            exchange="XNAS",
            currency="USD",
            is_primary=True,
            listed_date=date(2012, 5, 18),
        ),
        ticker="FB",
    )
    await uow.listings.transition_listing_ticker(
        meta_listing.listing_id,
        ListingTickerTransition(ticker="META", effective_date=date(2022, 6, 9)),
    )

    # Another company immediately reuses FB on XNAS on 2022-06-09
    other_issuer, _ = await uow.issuers.create_issuer_with_history(
        IssuerHistoryInput(
            legal_name="Future Brands Corp.",
            cik="0009999901",
            country="US",
            valid_from=date(2022, 6, 9),
        )
    )
    other_inst = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=other_issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    other_listing, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=other_inst.instrument_id,
            exchange="XNAS",
            currency="USD",
            listed_date=date(2022, 6, 9),
        ),
        ticker="FB",
    )

    # 2020: FB -> Meta listing with historical legal_name "Facebook, Inc."
    res_2020 = await resolution_svc.resolve_ticker("fb", date(2020, 1, 15), exchange="xnas")
    assert res_2020 is not None
    assert res_2020.listing_id == meta_listing.listing_id
    assert res_2020.instrument_id == meta_inst.instrument_id
    assert res_2020.issuer_id == meta_issuer.issuer_id
    assert res_2020.ticker == "FB"
    assert res_2020.legal_name == "Facebook, Inc."

    # 2022-06-08 (day before ticker change): FB still resolves to Meta with updated legal name
    res_before = await resolution_svc.resolve_ticker("FB", date(2022, 6, 8), exchange="XNAS")
    assert res_before is not None
    assert res_before.listing_id == meta_listing.listing_id
    assert res_before.legal_name == "Meta Platforms, Inc."
    assert await resolution_svc.resolve_ticker("META", date(2022, 6, 8), exchange="XNAS") is None

    # 2022-06-09 (exact transition date): META -> Meta listing, FB -> Future Brands listing
    res_meta = await resolution_svc.resolve_ticker("meta", date(2022, 6, 9), exchange="xnas")
    assert res_meta is not None
    assert res_meta.listing_id == meta_listing.listing_id
    assert res_meta.instrument_id == meta_inst.instrument_id
    assert res_meta.ticker == "META"

    res_reused_fb = await resolution_svc.resolve_ticker("FB", date(2022, 6, 9), exchange="XNAS")
    assert res_reused_fb is not None
    assert res_reused_fb.listing_id == other_listing.listing_id
    assert res_reused_fb.instrument_id == other_inst.instrument_id
    assert res_reused_fb.legal_name == "Future Brands Corp."


async def test_ticker_reuse_across_delisting_gap_and_boundaries(
    uow: SecurityMasterUnitOfWork,
    resolution_svc: ResolutionService,
) -> None:
    issuer_a = await uow.issuers.create_issuer()
    inst_a = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer_a.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    listing_a, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst_a.instrument_id,
            exchange="XNAS",
            currency="USD",
            listed_date=date(2010, 1, 1),
        ),
        ticker="XYZ",
    )
    await uow.listings.delist_listing(
        listing_a.listing_id,
        date(2018, 6, 1),
        DelistingReason.MERGER,
    )

    issuer_b = await uow.issuers.create_issuer()
    inst_b = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer_b.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    listing_b, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst_b.instrument_id,
            exchange="XNAS",
            currency="USD",
            listed_date=date(2019, 1, 1),
        ),
        ticker="XYZ",
    )

    # Before listing A
    assert await resolution_svc.resolve_ticker("XYZ", date(2009, 12, 31), exchange="XNAS") is None

    # Active period for A (including exact start and day before delisting)
    for d in (date(2010, 1, 1), date(2015, 7, 4), date(2018, 5, 31)):
        res = await resolution_svc.resolve_ticker("XYZ", d, exchange="XNAS")
        assert res is not None and res.listing_id == listing_a.listing_id
        assert res.instrument_id == inst_a.instrument_id

    # Gap between A delisting (inclusive boundary excluded) and B listing
    for d in (date(2018, 6, 1), date(2018, 12, 31)):
        assert await resolution_svc.resolve_ticker("XYZ", d, exchange="XNAS") is None

    # Active period for B
    res_b = await resolution_svc.resolve_ticker("XYZ", date(2019, 1, 1), exchange="XNAS")
    assert res_b is not None and res_b.listing_id == listing_b.listing_id
    assert res_b.instrument_id == inst_b.instrument_id


async def test_cross_exchange_ambiguity_and_unclosed_delisted_defense(
    uow: SecurityMasterUnitOfWork,
    resolution_svc: ResolutionService,
) -> None:
    issuer = await uow.issuers.create_issuer()
    inst = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    listing_ny, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst.instrument_id,
            exchange="XNYS",
            currency="USD",
            listed_date=date(2015, 5, 21),
        ),
        ticker="SHOP",
    )
    listing_to, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst.instrument_id,
            exchange="XTSE",
            currency="CAD",
            listed_date=date(2015, 5, 21),
        ),
        ticker="SHOP",
    )

    # Omitting exchange raises AmbiguousResolutionError with both matches
    with pytest.raises(AmbiguousResolutionError) as exc_info:
        await resolution_svc.resolve_ticker("SHOP", date(2023, 1, 15))
    assert len(exc_info.value.matches) == 2

    # resolve_ticker_matches returns all venues sorted by exchange
    all_matches = await resolution_svc.resolve_ticker_matches("SHOP", date(2023, 1, 15))
    assert [m.listing_id for m in all_matches] == [listing_ny.listing_id, listing_to.listing_id]

    # Specifying exchange disambiguates cleanly
    ny_only = await resolution_svc.resolve_ticker("SHOP", date(2023, 1, 15), exchange="XNYS")
    assert ny_only is not None and ny_only.listing_id == listing_ny.listing_id

    # Defense-in-depth: listing with delisted_date set while ticker was left open
    stale_listing = await uow.listings.create_listing(
        ListingCreate(
            instrument_id=inst.instrument_id,
            exchange="XLON",
            currency="GBP",
            listed_date=date(2016, 1, 1),
            delisted_date=date(2020, 1, 1),
            delisting_reason=DelistingReason.VOLUNTARY,
        )
    )
    await uow.listings.add_listing_ticker(
        ListingTickerCreate(
            listing_id=stale_listing.listing_id,
            ticker="SHOPL",
            valid_from=date(2016, 1, 1),
            valid_to=None,
        )
    )
    assert await resolution_svc.resolve_ticker("SHOPL", date(2019, 12, 31)) is not None
    assert await resolution_svc.resolve_ticker("SHOPL", date(2020, 1, 1)) is None


async def test_unified_identifier_resolution_all_schemes_and_cik(
    uow: SecurityMasterUnitOfWork,
    resolution_svc: ResolutionService,
) -> None:
    issuer, _ = await uow.issuers.create_issuer_with_history(
        IssuerHistoryInput(
            legal_name="Acme Global Inc.",
            cik="0001112223",
            country="US",
            valid_from=date(2015, 1, 1),
        )
    )
    inst = await uow.instruments.create_instrument(
        InstrumentCreate(
            issuer_id=issuer.issuer_id,
            security_type=SecurityType.COMMON_STOCK,
            share_class="Class A",
            share_class_figi="BBG001S5N8V8",
            is_primary=True,
        )
    )
    listing_to, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst.instrument_id,
            exchange="XTSE",
            currency="CAD",
            listed_date=date(2015, 1, 1),
        ),
        ticker="ACME",
    )
    listing_ny, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst.instrument_id,
            exchange="XNYS",
            currency="USD",
            listed_date=date(2017, 6, 1),
        ),
        ticker="ACME",
    )

    # Instrument-level identifiers with rotation + multiple concurrent FIGI_COMPOSITEs
    await uow.security_identifiers.add_security_identifier(
        SecurityIdentifierCreate(
            instrument_id=inst.instrument_id,
            identifier_type=SecurityIdentifierType.ISIN,
            identifier_value="US0001112223",
            valid_from=date(2015, 1, 1),
        )
    )
    await uow.security_identifiers.add_security_identifier(
        SecurityIdentifierCreate(
            instrument_id=inst.instrument_id,
            identifier_type=SecurityIdentifierType.CUSIP,
            identifier_value="000111222",
            valid_from=date(2015, 1, 1),
        )
    )
    await uow.security_identifiers.transition_security_identifier(
        inst.instrument_id,
        SecurityIdentifierTransition(
            identifier_type=SecurityIdentifierType.CUSIP,
            identifier_value="000111999",
            effective_date=date(2020, 1, 1),
        ),
    )
    await uow.security_identifiers.add_security_identifier(
        SecurityIdentifierCreate(
            instrument_id=inst.instrument_id,
            identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
            identifier_value="BBG000USCOMP",
            valid_from=date(2017, 6, 1),
        )
    )
    await uow.security_identifiers.add_security_identifier(
        SecurityIdentifierCreate(
            instrument_id=inst.instrument_id,
            identifier_type=SecurityIdentifierType.FIGI_COMPOSITE,
            identifier_value="BBG000CACOMP",
            valid_from=date(2015, 1, 1),
        )
    )

    # Listing-level identifiers with rotation
    await uow.listing_identifiers.add_listing_identifier(
        ListingIdentifierCreate(
            listing_id=listing_ny.listing_id,
            identifier_type=ListingIdentifierType.SEDOL,
            identifier_value="B000001",
            valid_from=date(2017, 6, 1),
        )
    )
    await uow.listing_identifiers.transition_listing_identifier(
        listing_ny.listing_id,
        ListingIdentifierTransition(
            identifier_type=ListingIdentifierType.SEDOL,
            identifier_value="B000002",
            effective_date=date(2021, 3, 1),
        ),
    )
    await uow.listing_identifiers.add_listing_identifier(
        ListingIdentifierCreate(
            listing_id=listing_ny.listing_id,
            identifier_type=ListingIdentifierType.RIC,
            identifier_value="ACME.N",
            valid_from=date(2017, 6, 1),
        )
    )

    # 1. Venue-less ISIN leaves listing_id=None by default
    isin_res = await resolution_svc.resolve_identifier(
        SecurityIdentifierType.ISIN, "us0001112223", date(2019, 6, 1)
    )
    assert isin_res is not None
    assert isin_res.instrument_id == inst.instrument_id
    assert isin_res.issuer_id == issuer.issuer_id
    assert isin_res.listing_id is None
    assert isin_res.matched_scheme == "ISIN"

    # 2. ISIN with exchange hint resolves that venue's listing; unknown venue -> None
    isin_ny = await resolution_svc.resolve_identifier(
        "isin", "US0001112223", date(2019, 6, 1), exchange="XNYS"
    )
    assert isin_ny is not None and isin_ny.listing_id == listing_ny.listing_id
    assert isin_ny.ticker == "ACME"
    assert (
        await resolution_svc.resolve_identifier(
            "ISIN", "US0001112223", date(2019, 6, 1), exchange="XLON"
        )
        is None
    )

    # 3. ISIN with resolve_canonical_listing picks deterministic active listing
    isin_canon_earliest = await resolution_svc.resolve_identifier(
        "ISIN", "US0001112223", date(2019, 6, 1), resolve_canonical_listing=True
    )
    assert isin_canon_earliest is not None and isin_canon_earliest.listing_id == listing_to.listing_id

    isin_canon_pref = await resolution_svc.resolve_identifier(
        "ISIN",
        "US0001112223",
        date(2019, 6, 1),
        resolve_canonical_listing=True,
        preferred_exchanges=("XNYS", "XNAS"),
    )
    assert isin_canon_pref is not None and isin_canon_pref.listing_id == listing_ny.listing_id

    # 4. CUSIP rotation boundaries
    cusip_old = await resolution_svc.resolve_identifier("CUSIP", "000111222", date(2019, 12, 31))
    assert cusip_old is not None and cusip_old.instrument_id == inst.instrument_id
    assert await resolution_svc.resolve_identifier("CUSIP", "000111222", date(2020, 1, 1)) is None
    cusip_new = await resolution_svc.resolve_identifier("CUSIP", "000111999", date(2020, 1, 1))
    assert cusip_new is not None and cusip_new.instrument_id == inst.instrument_id

    # 5. Concurrent FIGI_COMPOSITEs both resolve to the same instrument
    c_us = await resolution_svc.resolve_identifier(
        "FIGI_COMPOSITE", "BBG000USCOMP", date(2019, 1, 1)
    )
    c_ca = await resolution_svc.resolve_identifier(
        "FIGI_COMPOSITE", "BBG000CACOMP", date(2019, 1, 1)
    )
    assert c_us is not None and c_ca is not None
    assert c_us.instrument_id == c_ca.instrument_id == inst.instrument_id

    # 6. Static SHARE_CLASS_FIGI
    sc_figi = await resolution_svc.resolve_identifier(
        ResolutionIdentifierType.SHARE_CLASS_FIGI,
        "bbg001s5n8v8",
        date(2022, 1, 1),
        exchange="XNYS",
    )
    assert sc_figi is not None
    assert sc_figi.instrument_id == inst.instrument_id
    assert sc_figi.listing_id == listing_ny.listing_id
    assert sc_figi.matched_scheme == "SHARE_CLASS_FIGI"

    # 7. Listing-level SEDOL rotation + RIC
    sedol_old = await resolution_svc.resolve_identifier(
        ListingIdentifierType.SEDOL, "B000001", date(2021, 2, 28)
    )
    assert sedol_old is not None and sedol_old.listing_id == listing_ny.listing_id
    assert await resolution_svc.resolve_identifier("SEDOL", "B000001", date(2021, 3, 1)) is None
    sedol_new = await resolution_svc.resolve_identifier("SEDOL", "B000002", date(2021, 3, 1))
    assert sedol_new is not None and sedol_new.listing_id == listing_ny.listing_id
    assert (
        await resolution_svc.resolve_identifier(
            "SEDOL", "B000002", date(2021, 3, 1), exchange="XTSE"
        )
        is None
    )
    ric_res = await resolution_svc.resolve_identifier("RIC", "acme.n", date(2021, 3, 1))
    assert ric_res is not None and ric_res.listing_id == listing_ny.listing_id

    # 8. Dedicated CIK resolution
    cik_res = await resolution_svc.resolve_issuer_by_cik(
        "0001112223", date(2021, 1, 1), include_instruments=True
    )
    assert cik_res is not None
    assert cik_res.issuer_id == issuer.issuer_id
    assert cik_res.legal_name == "Acme Global Inc."
    assert [i.instrument_id for i in cik_res.instruments] == [inst.instrument_id]
    assert await resolution_svc.resolve_issuer_by_cik("0001112223", date(2014, 12, 31)) is None


async def test_batch_ticker_and_identifier_resolution(
    uow: SecurityMasterUnitOfWork,
    resolution_svc: ResolutionService,
) -> None:
    assert await resolution_svc.resolve_tickers_batch([]) == []
    assert await resolution_svc.resolve_identifiers_batch([]) == []

    issuer = await uow.issuers.create_issuer()
    inst = await uow.instruments.create_instrument(
        InstrumentCreate(
            issuer_id=issuer.issuer_id,
            security_type=SecurityType.COMMON_STOCK,
            share_class_figi="BBG00BATCH01",
        )
    )
    listing, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst.instrument_id,
            exchange="XNAS",
            currency="USD",
            listed_date=date(2018, 1, 1),
        ),
        ticker="OLDT",
    )
    await uow.listings.transition_listing_ticker(
        listing.listing_id,
        ListingTickerTransition(ticker="NEWT", effective_date=date(2021, 1, 1)),
    )
    await uow.security_identifiers.add_security_identifier(
        SecurityIdentifierCreate(
            instrument_id=inst.instrument_id,
            identifier_type=SecurityIdentifierType.ISIN,
            identifier_value="US9990001112",
            valid_from=date(2018, 1, 1),
        )
    )
    await uow.listing_identifiers.add_listing_identifier(
        ListingIdentifierCreate(
            listing_id=listing.listing_id,
            identifier_type=ListingIdentifierType.SEDOL,
            identifier_value="B999001",
            valid_from=date(2018, 1, 1),
        )
    )

    ticker_results = await resolution_svc.resolve_tickers_batch(
        [
            TickerLookupKey(ticker="oldt", exchange="xnas", as_of_date=date(2020, 6, 1)),
            TickerLookupKey(ticker="oldt", exchange="xnas", as_of_date=date(2021, 6, 1)),
            TickerLookupKey(ticker="newt", exchange="xnas", as_of_date=date(2021, 6, 1)),
            TickerLookupKey(ticker="missing", exchange="xnas", as_of_date=date(2021, 6, 1)),
        ]
    )
    assert len(ticker_results) == 4
    assert ticker_results[0] is not None and ticker_results[0].listing_id == listing.listing_id
    assert ticker_results[1] is None
    assert ticker_results[2] is not None and ticker_results[2].listing_id == listing.listing_id
    assert ticker_results[3] is None

    ident_results = await resolution_svc.resolve_identifiers_batch(
        [
            IdentifierLookupKey(
                identifier_type=ResolutionIdentifierType.SEDOL,
                identifier_value="b999001",
                as_of_date=date(2022, 1, 1),
            ),
            IdentifierLookupKey(
                identifier_type=ResolutionIdentifierType.ISIN,
                identifier_value="us9990001112",
                as_of_date=date(2022, 1, 1),
            ),
            IdentifierLookupKey(
                identifier_type=ResolutionIdentifierType.ISIN,
                identifier_value="us9990001112",
                exchange="XNAS",
                as_of_date=date(2022, 1, 1),
            ),
            IdentifierLookupKey(
                identifier_type=ResolutionIdentifierType.SHARE_CLASS_FIGI,
                identifier_value="BBG00BATCH01",
                as_of_date=date(2022, 1, 1),
            ),
            IdentifierLookupKey(
                identifier_type=ResolutionIdentifierType.CUSIP,
                identifier_value="DOESNOTEXIST",
                as_of_date=date(2022, 1, 1),
            ),
        ]
    )
    assert len(ident_results) == 5
    assert ident_results[0] is not None and ident_results[0].listing_id == listing.listing_id
    assert ident_results[1] is not None and ident_results[1].instrument_id == inst.instrument_id
    assert ident_results[1].listing_id is None
    assert ident_results[2] is not None and ident_results[2].listing_id == listing.listing_id
    assert ident_results[3] is not None and ident_results[3].instrument_id == inst.instrument_id
    assert ident_results[4] is None


async def test_pool_backed_read_only_service_execution(
    postgres_client: PostgresClient,
) -> None:
    """Verify pool-backed services open READ ONLY transactions cleanly."""
    svc = ResolutionService(postgres_client)
    result = await svc.resolve_ticker("NONEXISTENT_POOL_SYM", date(2024, 1, 1), exchange="XNAS")
    assert result is None
