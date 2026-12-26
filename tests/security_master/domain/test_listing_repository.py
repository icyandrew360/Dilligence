"""Integration tests for ListingRepository (reference.listing & reference.listing_ticker)."""

from __future__ import annotations

import asyncio
from datetime import date
from uuid import UUID

import pytest

from sw.security_master.database.db.postgres import PostgresClient
from sw.security_master.domain.enums import (
    DelistingReason,
    ListingIdentifierType,
    ListingStatus,
    SecurityType,
)
from sw.security_master.domain.exceptions import (
    TemporalOverlapError,
    TemporalValidationError,
)
from sw.security_master.domain.models import (
    InstrumentCreate,
    ListingCreate,
    ListingIdentifierCreate,
    ListingTickerTransition,
    ListingUpdate,
)
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork


async def _create_instrument(uow: SecurityMasterUnitOfWork) -> UUID:
    issuer = await uow.issuers.create_issuer()
    inst = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    return inst.instrument_id


async def test_atomic_ticker_rollover_idempotent_noop_and_pit_resolution(
    uow: SecurityMasterUnitOfWork,
) -> None:
    inst_id = await _create_instrument(uow)
    listing, initial_ticker = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst_id,
            exchange="xnas",
            currency="usd",
            is_primary=True,
            listed_date=date(2012, 5, 18),
        ),
        ticker="fb",
    )
    assert listing.exchange == "XNAS"
    assert listing.currency == "USD"
    assert initial_ticker.exchange == "XNAS"
    assert initial_ticker.ticker == "FB"
    assert initial_ticker.valid_from == date(2012, 5, 18)
    assert initial_ticker.valid_to is None

    # Atomic rollover: FB -> META effective 2022-06-09
    rollover = await uow.listings.transition_listing_ticker(
        listing.listing_id,
        ListingTickerTransition(ticker="meta", effective_date=date(2022, 6, 9)),
    )
    assert rollover.changed is True
    assert rollover.closed is not None
    assert rollover.closed.listing_ticker_id == initial_ticker.listing_ticker_id
    assert rollover.closed.valid_to == date(2022, 6, 9)
    assert rollover.opened.ticker == "META"
    assert rollover.opened.exchange == "XNAS"
    assert rollover.opened.valid_from == date(2022, 6, 9)
    assert rollover.opened.valid_to is None

    # Idempotent replay with lowercase "meta" and same effective_date -> returns existing active row
    noop = await uow.listings.transition_listing_ticker(
        listing.listing_id,
        ListingTickerTransition(ticker="meta", effective_date=date(2022, 6, 9)),
    )
    assert noop.changed is False
    assert noop.closed is None
    assert noop.opened == rollover.opened

    # Invalid effective_date for a DIFFERENT ticker -> TemporalValidationError, state untouched
    with pytest.raises(TemporalValidationError):
        await uow.listings.transition_listing_ticker(
            listing.listing_id,
            ListingTickerTransition(ticker="META2", effective_date=date(2022, 6, 9)),
        )
    assert await uow.listings.get_active_ticker(listing.listing_id) == rollover.opened

    # Point-in-time resolution (case-insensitive)
    pit_fb = await uow.listings.resolve_by_ticker("fb", exchange="xnas", as_of=date(2022, 6, 8))
    assert [row.listing_id for row in pit_fb] == [listing.listing_id]

    pit_fb_after = await uow.listings.resolve_by_ticker(
        "FB", exchange="XNAS", as_of=date(2022, 6, 9)
    )
    assert pit_fb_after == []

    pit_meta = await uow.listings.resolve_by_ticker("meta", exchange="xnas", as_of=date(2022, 6, 9))
    assert [row.listing_id for row in pit_meta] == [listing.listing_id]


async def test_ticker_rollover_rolls_back_atomically_on_exchange_collision(
    uow: SecurityMasterUnitOfWork,
) -> None:
    inst_a = await _create_instrument(uow)
    inst_b = await _create_instrument(uow)

    listing_a, ticker_a = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst_a,
            exchange="XNAS",
            currency="USD",
            listed_date=date(2015, 1, 1),
        ),
        ticker="OLD_A",
    )
    await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst_b,
            exchange="XNAS",
            currency="USD",
            listed_date=date(2015, 1, 1),
        ),
        ticker="TAKEN",
    )

    # Attempt to transition listing_a to TAKEN (held by listing_b on XNAS) -> must fail & rollback
    with pytest.raises(TemporalOverlapError) as exc_info:
        await uow.listings.transition_listing_ticker(
            listing_a.listing_id,
            ListingTickerTransition(ticker="TAKEN", effective_date=date(2023, 1, 1)),
        )
    assert exc_info.value.constraint_name == "excl_listing_ticker_exchange_ticker_no_overlap"

    # Crucial atomicity check: OLD_A MUST still be open (valid_to IS NULL)
    active_a = await uow.listings.get_active_ticker(listing_a.listing_id)
    assert active_a is not None
    assert active_a.listing_ticker_id == ticker_a.listing_ticker_id
    assert active_a.ticker == "OLD_A"
    assert active_a.valid_to is None


async def test_cross_listing_ticker_reuse_within_single_uow(
    uow: SecurityMasterUnitOfWork,
) -> None:
    inst_a = await _create_instrument(uow)
    inst_b = await _create_instrument(uow)

    listing_a, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst_a,
            exchange="XNAS",
            currency="USD",
            listed_date=date(2012, 5, 18),
        ),
        ticker="FB",
    )
    listing_b = await uow.listings.create_listing(
        ListingCreate(
            instrument_id=inst_b,
            exchange="XNAS",
            currency="USD",
            listed_date=date(2022, 6, 9),
        )
    )

    # Close FB on listing_a -> META, then immediately reuse FB on listing_b on 2022-06-09
    await uow.listings.transition_listing_ticker(
        listing_a.listing_id,
        ListingTickerTransition(ticker="META", effective_date=date(2022, 6, 9)),
    )
    reused = await uow.listings.transition_listing_ticker(
        listing_b.listing_id,
        ListingTickerTransition(ticker="FB", effective_date=date(2022, 6, 9)),
    )
    assert reused.changed is True
    assert reused.closed is None
    assert reused.opened.ticker == "FB"

    history_fb = await uow.listings.resolve_by_ticker("FB", exchange="XNAS")
    assert [(r.listing_id, r.valid_from, r.valid_to) for r in history_fb] == [
        (listing_a.listing_id, date(2012, 5, 18), date(2022, 6, 9)),
        (listing_b.listing_id, date(2022, 6, 9), None),
    ]


async def test_primary_listing_swap_and_delist_closes_temporal_children(
    uow: SecurityMasterUnitOfWork,
) -> None:
    inst_id = await _create_instrument(uow)
    listing_a, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst_id,
            exchange="XNAS",
            currency="USD",
            is_primary=True,
            listed_date=date(2015, 1, 1),
        ),
        ticker="ACME",
    )
    listing_b = await uow.listings.create_listing(
        ListingCreate(
            instrument_id=inst_id,
            exchange="XNYS",
            currency="USD",
            listed_date=date(2018, 1, 1),
        )
    )
    await uow.identifiers.add_listing_identifier(
        ListingIdentifierCreate(
            listing_id=listing_a.listing_id,
            identifier_type=ListingIdentifierType.SEDOL,
            identifier_value="2046251",
            valid_from=date(2015, 1, 1),
        )
    )

    # Swap primary to listing_b
    promoted_b = await uow.listings.set_primary_listing(inst_id, listing_b.listing_id)
    assert promoted_b.is_primary is True
    refreshed_a = await uow.listings.get_listing(listing_a.listing_id)
    assert refreshed_a is not None and refreshed_a.is_primary is False

    # Update listing currency
    patched_b = await uow.listings.update_listing(
        listing_b.listing_id,
        ListingUpdate(currency="eur"),
    )
    assert patched_b.currency == "EUR"

    # Delist listing_a -> closes active ticker and listing_identifier atomically
    delisted_a = await uow.listings.delist_listing(
        listing_a.listing_id,
        date(2024, 6, 1),
        DelistingReason.MERGER,
    )
    assert delisted_a.status == ListingStatus.DELISTED
    assert delisted_a.delisted_date == date(2024, 6, 1)
    assert delisted_a.delisting_reason == DelistingReason.MERGER
    assert delisted_a.is_primary is False

    assert await uow.listings.get_active_ticker(listing_a.listing_id) is None
    tickers = await uow.listings.list_tickers(listing_a.listing_id)
    assert len(tickers) == 1 and tickers[0].valid_to == date(2024, 6, 1)

    idents = await uow.identifiers.list_listing_identifiers(listing_a.listing_id)
    assert len(idents) == 1 and idents[0].valid_to == date(2024, 6, 1)


async def test_concurrent_ticker_transitions_serialize_cleanly(
    postgres_client: PostgresClient,
) -> None:
    """Verify two concurrent pool transactions serialize on listing FOR UPDATE without corruption."""
    async with SecurityMasterUnitOfWork(postgres_client) as setup_uow:
        issuer = await setup_uow.issuers.create_issuer()
        inst = await setup_uow.instruments.create_instrument(
            InstrumentCreate(issuer_id=issuer.issuer_id, security_type=SecurityType.COMMON_STOCK)
        )
        listing, _ = await setup_uow.listings.create_listing_with_ticker(
            ListingCreate(
                instrument_id=inst.instrument_id,
                exchange="XNAS",
                currency="USD",
                listed_date=date(2020, 1, 1),
            ),
            ticker="CONC0",
        )

    try:

        async def _transition(new_ticker: str, eff_date: date) -> str:
            try:
                async with SecurityMasterUnitOfWork(postgres_client) as tx:
                    res = await tx.listings.transition_listing_ticker(
                        listing.listing_id,
                        ListingTickerTransition(ticker=new_ticker, effective_date=eff_date),
                    )
                    return f"ok:{res.opened.ticker}"
            except TemporalValidationError:
                return "validation_error"

        # Both race with the same effective_date; one commits first, the second sees active
        # valid_from == 2022-01-01 and cleanly fails with TemporalValidationError.
        outcomes = await asyncio.gather(
            _transition("CONC1", date(2022, 1, 1)),
            _transition("CONC2", date(2022, 1, 1)),
        )
        ok_results = [o for o in outcomes if o.startswith("ok:")]
        err_results = [o for o in outcomes if o == "validation_error"]
        assert len(ok_results) == 1
        assert len(err_results) == 1

        async with SecurityMasterUnitOfWork(postgres_client) as verify_uow:
            tickers = await verify_uow.listings.list_tickers(listing.listing_id)
            assert len(tickers) == 2
            assert tickers[0].ticker == "CONC0"
            assert tickers[0].valid_to == date(2022, 1, 1)
            assert tickers[1].valid_from == date(2022, 1, 1)
            assert tickers[1].valid_to is None
    finally:
        async with (
            postgres_client.connection() as conn,
            conn.transaction(),
            conn.cursor() as cur,
        ):
            await cur.execute(
                "DELETE FROM reference.listing_ticker WHERE listing_id = %s",
                (listing.listing_id,),
            )
            await cur.execute(
                "DELETE FROM reference.listing WHERE listing_id = %s",
                (listing.listing_id,),
            )
            await cur.execute(
                "DELETE FROM reference.instrument WHERE instrument_id = %s",
                (inst.instrument_id,),
            )
            await cur.execute(
                "DELETE FROM reference.issuer WHERE issuer_id = %s",
                (issuer.issuer_id,),
            )


async def test_find_active_by_issuer_exchange_ticker(uow: SecurityMasterUnitOfWork) -> None:
    issuer_a = await uow.issuers.create_issuer()
    issuer_b = await uow.issuers.create_issuer()
    inst_a = await uow.instruments.create_instrument(
        InstrumentCreate(issuer_id=issuer_a.issuer_id, security_type=SecurityType.COMMON_STOCK)
    )
    listing_a, _ = await uow.listings.create_listing_with_ticker(
        ListingCreate(
            instrument_id=inst_a.instrument_id,
            exchange="XNAS",
            currency="USD",
            listed_date=date(2015, 1, 1),
        ),
        ticker="OLDX",
    )

    # Active match is case-insensitive and scoped to issuer_id
    found = await uow.listings.find_active_by_issuer_exchange_ticker(
        issuer_a.issuer_id, "xnas", "oldx"
    )
    assert found is not None
    assert found.listing_id == listing_a.listing_id
    assert found.instrument_id == inst_a.instrument_id

    # Different issuer or exchange does not match
    assert (
        await uow.listings.find_active_by_issuer_exchange_ticker(issuer_b.issuer_id, "XNAS", "OLDX")
        is None
    )
    assert (
        await uow.listings.find_active_by_issuer_exchange_ticker(issuer_a.issuer_id, "XNYS", "OLDX")
        is None
    )

    # After ticker transition, historical ticker no longer matches active lookup
    await uow.listings.transition_listing_ticker(
        listing_a.listing_id,
        ListingTickerTransition(ticker="NEWX", effective_date=date(2022, 1, 1)),
    )
    assert (
        await uow.listings.find_active_by_issuer_exchange_ticker(issuer_a.issuer_id, "XNAS", "OLDX")
        is None
    )
    found_new = await uow.listings.find_active_by_issuer_exchange_ticker(
        issuer_a.issuer_id, "XNAS", "NEWX"
    )
    assert found_new is not None
    assert found_new.listing_id == listing_a.listing_id
