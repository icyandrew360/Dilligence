"""Integration tests for UniverseService (survivorship-bias-free PIT snapshots, ranges, diffs)."""

from __future__ import annotations

from datetime import date

import polars as pl
import pytest

from sw.security_master.application import UniverseFilter, UniverseService
from sw.security_master.domain.enums import (
    DelistingReason,
    InstrumentStatus,
    IssuerStatus,
    SecurityType,
    UniverseGrain,
)
from sw.security_master.domain.models import (
    InstrumentCreate,
    InstrumentUpdate,
    IssuerHistoryInput,
    IssuerHistoryTransition,
    IssuerUpdate,
    ListingCreate,
    ListingTickerTransition,
)
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork


async def test_survivorship_bias_free_universe_delistings_ipos_and_symbol_changes(
    uow: SecurityMasterUnitOfWork,
    universe_svc: UniverseService,
) -> None:
    # 1. Surviving stock (FB -> META)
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

    # 2. Delisted-by-merger stock (status='delisted', is_primary=FALSE today!)
    merged_issuer, _ = await uow.issuers.create_issuer_with_history(
        IssuerHistoryInput(
            legal_name="Acquired Corp.",
            country="US",
            valid_from=date(2014, 1, 1),
        )
    )
    merged_inst = await uow.instruments.create_instrument(
        InstrumentCreate(
            issuer_id=merged_issuer.issuer_id,
            security_type=SecurityType.COMMON_STOCK,
            is_primary=True,
        )
    )
    merged_listing, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=merged_inst.instrument_id,
            exchange="XNAS",
            currency="USD",
            is_primary=True,
            listed_date=date(2014, 1, 1),
        ),
        ticker="ACQD",
    )
    await uow.listings.delist_listing(
        merged_listing.listing_id, date(2021, 5, 1), DelistingReason.MERGER
    )
    await uow.instruments.update_instrument(
        merged_inst.instrument_id, InstrumentUpdate(status=InstrumentStatus.MERGED)
    )
    await uow.issuers.update_issuer(
        merged_issuer.issuer_id, IssuerUpdate(status=IssuerStatus.MERGED)
    )

    # 3. Bankrupt stock (all current-state statuses set to bankrupt/delisted!)
    bk_issuer, _ = await uow.issuers.create_issuer_with_history(
        IssuerHistoryInput(
            legal_name="Failed Energy Co.",
            country="US",
            valid_from=date(2012, 1, 1),
        )
    )
    bk_inst = await uow.instruments.create_instrument(
        InstrumentCreate(
            issuer_id=bk_issuer.issuer_id,
            security_type=SecurityType.COMMON_STOCK,
        )
    )
    bk_listing, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=bk_inst.instrument_id,
            exchange="XNYS",
            currency="USD",
            listed_date=date(2012, 1, 1),
        ),
        ticker="FAIL",
    )
    await uow.listings.delist_listing(
        bk_listing.listing_id, date(2020, 6, 15), DelistingReason.BANKRUPTCY
    )
    await uow.instruments.update_instrument(
        bk_inst.instrument_id, InstrumentUpdate(status=InstrumentStatus.BANKRUPT)
    )
    await uow.issuers.update_issuer(bk_issuer.issuer_id, IssuerUpdate(status=IssuerStatus.BANKRUPT))

    # 4. Future IPO (listed 2023-03-01)
    ipo_issuer, _ = await uow.issuers.create_issuer_with_history(
        IssuerHistoryInput(legal_name="New IPO Inc.", country="US", valid_from=date(2023, 3, 1))
    )
    ipo_inst = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=ipo_issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    ipo_listing, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=ipo_inst.instrument_id,
            exchange="XNAS",
            currency="USD",
            listed_date=date(2023, 3, 1),
        ),
        ticker="NIPO",
    )

    # 5. Edge cases that MUST be excluded from PIT universes:
    #    - listed_date IS NULL
    #    - empty half-open interval (listed_date == delisted_date)
    null_date_inst = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=meta_issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    await uow.listings.create_listing(
        ListingCreate(
            instrument_id=null_date_inst.instrument_id,
            exchange="XNAS",
            currency="USD",
            listed_date=None,
        )
    )
    empty_interval_inst = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=meta_issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    await uow.listings.create_listing(
        ListingCreate(
            instrument_id=empty_interval_inst.instrument_id,
            exchange="XNAS",
            currency="USD",
            listed_date=date(2019, 6, 1),
            delisted_date=date(2019, 6, 1),
            delisting_reason=DelistingReason.VOLUNTARY,
        )
    )

    us_filter = UniverseFilter(
        exchanges=("XNAS", "XNYS"),
        security_types=(SecurityType.COMMON_STOCK,),
    )

    # Historical snapshot 2019-06-01: includes FB, ACQD, FAIL; excludes NIPO, NULL listed_date, empty interval
    snap_2019 = await universe_svc.get_active_universe(date(2019, 6, 1), us_filter)
    by_listing_2019 = {m.listing_id: m for m in snap_2019.members}
    assert set(by_listing_2019) == {
        meta_listing.listing_id,
        merged_listing.listing_id,
        bk_listing.listing_id,
    }
    assert by_listing_2019[meta_listing.listing_id].ticker == "FB"
    assert by_listing_2019[meta_listing.listing_id].legal_name == "Facebook, Inc."
    assert by_listing_2019[merged_listing.listing_id].ticker == "ACQD"
    assert by_listing_2019[bk_listing.listing_id].ticker == "FAIL"

    # Exact delisting boundary: FAIL active on 2020-06-14, excluded on 2020-06-15
    snap_day_before_bk = await universe_svc.get_active_universe(date(2020, 6, 14), us_filter)
    assert bk_listing.listing_id in {m.listing_id for m in snap_day_before_bk.members}

    snap_day_of_bk = await universe_svc.get_active_universe(date(2020, 6, 15), us_filter)
    assert bk_listing.listing_id not in {m.listing_id for m in snap_day_of_bk.members}

    # Exact IPO boundary: NIPO excluded 2023-02-28, included 2023-03-01 alongside META
    snap_pre_ipo = await universe_svc.get_active_universe(date(2023, 2, 28), us_filter)
    assert [m.listing_id for m in snap_pre_ipo.members] == [meta_listing.listing_id]
    assert snap_pre_ipo.members[0].ticker == "META"
    assert snap_pre_ipo.members[0].legal_name == "Meta Platforms, Inc."

    snap_ipo_day = await universe_svc.get_active_universe(date(2023, 3, 1), us_filter)
    assert {m.listing_id for m in snap_ipo_day.members} == {
        meta_listing.listing_id,
        ipo_listing.listing_id,
    }

    # Diff between 2019-06-01 and 2023-06-01
    diff = await universe_svc.diff_universe(date(2019, 6, 1), date(2023, 6, 1), us_filter)
    assert diff.retained_count == 1
    assert [m.listing_id for m in diff.added] == [ipo_listing.listing_id]
    removed_by_id = {ex.member.listing_id: ex for ex in diff.removed}
    assert set(removed_by_id) == {merged_listing.listing_id, bk_listing.listing_id}
    assert removed_by_id[merged_listing.listing_id].delisted_date == date(2021, 5, 1)
    assert removed_by_id[merged_listing.listing_id].delisting_reason == DelistingReason.MERGER
    assert removed_by_id[bk_listing.listing_id].delisted_date == date(2020, 6, 15)
    assert removed_by_id[bk_listing.listing_id].delisting_reason == DelistingReason.BANKRUPTCY

    # Date-range universe [2020-01-01, 2020-12-31] masks future delisting of ACQD (2021-05-01)!
    range_2020 = await universe_svc.get_universe_over_range(
        date(2020, 1, 1), date(2020, 12, 31), us_filter
    )
    range_by_id = {m.listing_id: m for m in range_2020}
    assert set(range_by_id) == {
        meta_listing.listing_id,
        merged_listing.listing_id,
        bk_listing.listing_id,
    }
    assert range_by_id[bk_listing.listing_id].delisted_date == date(2020, 6, 15)
    assert range_by_id[bk_listing.listing_id].delisting_reason == DelistingReason.BANKRUPTCY
    # Zero look-ahead past end_date=2020-12-31 for ACQD (which delisted in 2021)
    assert range_by_id[merged_listing.listing_id].delisted_date is None
    assert range_by_id[merged_listing.listing_id].delisting_reason is None


async def test_filters_pit_country_instrument_grain_and_polars_export(
    uow: SecurityMasterUnitOfWork,
    universe_svc: UniverseService,
) -> None:
    # Issuer redomiciles from US -> IE on 2021-01-01, dual-listed on XTSE (2015) and XNYS (2017)
    issuer, _ = await uow.issuers.create_issuer_with_history(
        IssuerHistoryInput(
            legal_name="Dual Co.",
            cik="0005556667",
            country="US",
            valid_from=date(2015, 1, 1),
        )
    )
    await uow.issuers.transition_issuer_history(
        issuer.issuer_id,
        IssuerHistoryTransition(
            legal_name="Dual Co. plc",
            cik="0005556667",
            country="IE",
            effective_date=date(2021, 1, 1),
        ),
    )
    inst = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    listing_to, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst.instrument_id,
            exchange="XTSE",
            currency="CAD",
            listed_date=date(2015, 1, 1),
        ),
        ticker="DUAL",
    )
    listing_ny, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst.instrument_id,
            exchange="XNYS",
            currency="USD",
            listed_date=date(2017, 1, 1),
        ),
        ticker="DUAL",
    )
    # Delist both later so is_primary=FALSE on both (verifies no survivorship bias in dedup)
    await uow.listings.delist_listing(listing_to.listing_id, date(2024, 1, 1))
    await uow.listings.delist_listing(listing_ny.listing_id, date(2024, 1, 1))

    # Listing without an active ticker (to test require_active_ticker)
    no_ticker_inst = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.ETF)
    )
    no_ticker_listing = await uow.listings.create_listing(
        ListingCreate(
            instrument_id=no_ticker_inst.instrument_id,
            exchange="XNYS",
            currency="USD",
            listed_date=date(2018, 1, 1),
        )
    )

    # PIT country filter: US in 2020, IE in 2022
    us_2020 = await universe_svc.get_active_universe(
        date(2020, 6, 1), UniverseFilter(countries=("US",), security_types=(SecurityType.COMMON_STOCK,))
    )
    assert {m.listing_id for m in us_2020.members} == {listing_to.listing_id, listing_ny.listing_id}

    us_2022 = await universe_svc.get_active_universe(
        date(2022, 6, 1), UniverseFilter(countries=("US",), security_types=(SecurityType.COMMON_STOCK,))
    )
    assert us_2022.members == ()

    ie_2022 = await universe_svc.get_active_universe(
        date(2022, 6, 1), UniverseFilter(countries=("IE",), security_types=(SecurityType.COMMON_STOCK,))
    )
    assert {m.listing_id for m in ie_2022.members} == {listing_to.listing_id, listing_ny.listing_id}

    # require_active_ticker toggles ETF listing with no ticker
    etf_all = await universe_svc.get_active_universe(
        date(2020, 6, 1),
        UniverseFilter(security_types=(SecurityType.ETF,), require_active_ticker=False),
    )
    assert [m.listing_id for m in etf_all.members] == [no_ticker_listing.listing_id]
    assert etf_all.members[0].ticker is None

    etf_req = await universe_svc.get_active_universe(
        date(2020, 6, 1),
        UniverseFilter(security_types=(SecurityType.ETF,), require_active_ticker=True),
    )
    assert etf_req.members == ()

    # Instrument-grain deduplication: earliest listed_date (XTSE) vs preferred_exchanges (XNYS)
    dedup_default = await universe_svc.get_active_universe(
        date(2020, 6, 1),
        UniverseFilter(
            security_types=(SecurityType.COMMON_STOCK,),
            grain=UniverseGrain.INSTRUMENT,
        ),
    )
    assert [m.listing_id for m in dedup_default.members] == [listing_to.listing_id]

    dedup_pref = await universe_svc.get_active_universe(
        date(2020, 6, 1),
        UniverseFilter(
            security_types=(SecurityType.COMMON_STOCK,),
            grain=UniverseGrain.INSTRUMENT,
            preferred_exchanges=("XNYS", "XNAS"),
        ),
    )
    assert [m.listing_id for m in dedup_pref.members] == [listing_ny.listing_id]

    # Polars export (non-empty and empty)
    df = dedup_pref.to_polars()
    assert isinstance(df, pl.DataFrame)
    assert df.shape == (1, 13)
    assert df["ticker"].to_list() == ["DUAL"]
    assert df["exchange"].to_list() == ["XNYS"]

    empty_snap = await universe_svc.get_active_universe(
        date(2020, 6, 1), UniverseFilter(exchanges=())
    )
    empty_df = empty_snap.to_polars()
    assert empty_df.shape == (0, 13)
    assert empty_df.schema["listed_date"] == pl.Date

    # Validation errors
    with pytest.raises(ValueError):
        await universe_svc.get_universe_over_range(date(2022, 1, 1), date(2021, 1, 1))
    with pytest.raises(ValueError):
        await universe_svc.diff_universe(date(2022, 1, 1), date(2021, 1, 1))
    with pytest.raises(ValueError):
        await universe_svc.get_universe_timeline(date(2022, 1, 1), date(2021, 1, 1))
    with pytest.raises(ValueError):
        await universe_svc.get_universe_timeline(buckets=11)
    with pytest.raises(ValueError):
        await universe_svc.get_universe_timeline(buckets=121)

    # Timeline density over the dual-listed issuer (listing vs instrument grain)
    timeline_listing = await universe_svc.get_universe_timeline(
        date(2015, 1, 1),
        date(2025, 1, 1),
        buckets=12,
        grain=UniverseGrain.LISTING,
    )
    assert timeline_listing.start_date == date(2015, 1, 1)
    assert timeline_listing.end_date == date(2025, 1, 1)
    assert timeline_listing.grain == UniverseGrain.LISTING
    assert len(timeline_listing.buckets) == 12
    assert timeline_listing.max_active_count >= 3

    timeline_inst = await universe_svc.get_universe_timeline(
        date(2015, 1, 1),
        date(2025, 1, 1),
        buckets=12,
        grain=UniverseGrain.INSTRUMENT,
    )
    assert timeline_inst.grain == UniverseGrain.INSTRUMENT
    assert len(timeline_inst.buckets) == 12
    assert timeline_inst.max_active_count <= timeline_listing.max_active_count
