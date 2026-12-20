"""Tests for temporal validity ranges and EXCLUDE USING gist overlap constraints."""

from __future__ import annotations

from datetime import date

import pytest
from psycopg import AsyncConnection, errors

from .conftest import create_instrument, create_issuer, create_listing


async def test_issuer_history_temporal_exclusion_and_adjacency(db_conn: AsyncConnection) -> None:
    issuer_id = await create_issuer(db_conn)

    async with db_conn.cursor() as cur:
        # Initial period [2010-01-01, 2021-10-28)
        await cur.execute(
            """
            INSERT INTO reference.issuer_history (
                issuer_id, legal_name, cik, country, valid_from, valid_to
            )
            VALUES (%s, 'Facebook, Inc.', '0001326801', 'US', '2010-01-01', '2021-10-28')
            """,
            (issuer_id,),
        )
        # Adjacent half-open period [2021-10-28, NULL) MUST succeed
        await cur.execute(
            """
            INSERT INTO reference.issuer_history (
                issuer_id, legal_name, cik, country, valid_from, valid_to
            )
            VALUES (%s, 'Meta Platforms, Inc.', '0001326801', 'US', '2021-10-28', NULL)
            """,
            (issuer_id,),
        )

    # Overlapping closed range must fail
    with pytest.raises(errors.ExclusionViolation):
        async with db_conn.transaction(), db_conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO reference.issuer_history (
                    issuer_id, legal_name, valid_from, valid_to
                )
                VALUES (%s, 'Overlap Corp', '2020-06-01', '2021-06-01')
                """,
                (issuer_id,),
            )

    # Overlapping open-ended range must fail
    with pytest.raises(errors.ExclusionViolation):
        async with db_conn.transaction(), db_conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO reference.issuer_history (
                    issuer_id, legal_name, valid_from, valid_to
                )
                VALUES (%s, 'Open Overlap Corp', '2025-01-01', NULL)
                """,
                (issuer_id,),
            )


async def test_listing_ticker_temporal_exclusion_and_reuse(db_conn: AsyncConnection) -> None:
    issuer_a = await create_issuer(db_conn)
    issuer_b = await create_issuer(db_conn)
    inst_a = await create_instrument(db_conn, issuer_a)
    inst_b = await create_instrument(db_conn, issuer_b)

    listing_a_xnas = await create_listing(db_conn, inst_a, exchange="XNAS")
    listing_b_xnas = await create_listing(db_conn, inst_b, exchange="XNAS")
    listing_b_xnys = await create_listing(db_conn, inst_b, exchange="XNYS")

    async with db_conn.cursor() as cur:
        # Listing A uses 'FB' on XNAS during [2012-05-18, 2022-06-09)
        await cur.execute(
            """
            INSERT INTO reference.listing_ticker (listing_id, exchange, ticker, valid_from, valid_to)
            VALUES (%s, 'XNAS', 'FB', '2012-05-18', '2022-06-09')
            """,
            (listing_a_xnas,),
        )
        # Listing A switches to 'META' on XNAS starting 2022-06-09 (adjacent -> allowed)
        await cur.execute(
            """
            INSERT INTO reference.listing_ticker (listing_id, exchange, ticker, valid_from, valid_to)
            VALUES (%s, 'XNAS', 'META', '2022-06-09', NULL)
            """,
            (listing_a_xnas,),
        )
        # Listing B reuses 'FB' on XNAS starting 2022-06-09 (adjacent -> allowed)
        await cur.execute(
            """
            INSERT INTO reference.listing_ticker (listing_id, exchange, ticker, valid_from, valid_to)
            VALUES (%s, 'XNAS', 'FB', '2022-06-09', NULL)
            """,
            (listing_b_xnas,),
        )
        # Same ticker 'META' on a DIFFERENT exchange (XNYS) concurrently -> allowed
        await cur.execute(
            """
            INSERT INTO reference.listing_ticker (listing_id, exchange, ticker, valid_from, valid_to)
            VALUES (%s, 'XNYS', 'META', '2022-06-09', NULL)
            """,
            (listing_b_xnys,),
        )

    # Another listing trying to use 'META' on XNAS concurrently -> rejected
    listing_c_xnas = await create_listing(
        db_conn, await create_instrument(db_conn, await create_issuer(db_conn)), exchange="XNAS"
    )
    with pytest.raises(errors.ExclusionViolation):
        async with db_conn.transaction(), db_conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO reference.listing_ticker (
                    listing_id, exchange, ticker, valid_from, valid_to
                )
                VALUES (%s, 'XNAS', 'META', '2023-01-01', '2024-01-01')
                """,
                (listing_c_xnas,),
            )

    # Same listing holding two different tickers at the same time -> rejected
    with pytest.raises(errors.ExclusionViolation):
        async with db_conn.transaction(), db_conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO reference.listing_ticker (
                    listing_id, exchange, ticker, valid_from, valid_to
                )
                VALUES (%s, 'XNAS', 'META2', '2023-01-01', '2024-01-01')
                """,
                (listing_a_xnas,),
            )


async def test_security_identifier_temporal_exclusion(db_conn: AsyncConnection) -> None:
    inst_a = await create_instrument(db_conn, await create_issuer(db_conn))
    inst_b = await create_instrument(db_conn, await create_issuer(db_conn))

    async with db_conn.cursor() as cur:
        # Instrument A holds CUSIP during [2010-01-01, 2020-01-01)
        await cur.execute(
            """
            INSERT INTO reference.security_identifier (
                instrument_id, identifier_type, identifier_value, valid_from, valid_to
            )
            VALUES (%s, 'CUSIP', '037833100', '2010-01-01', '2020-01-01')
            """,
            (inst_a,),
        )
        # Adjacent reuse by Instrument B starting 2020-01-01 -> allowed
        await cur.execute(
            """
            INSERT INTO reference.security_identifier (
                instrument_id, identifier_type, identifier_value, valid_from, valid_to
            )
            VALUES (%s, 'CUSIP', '037833100', '2020-01-01', NULL)
            """,
            (inst_b,),
        )
        # Multiple country-level FIGI_COMPOSITE values for the same instrument -> allowed
        await cur.execute(
            """
            INSERT INTO reference.security_identifier (
                instrument_id, identifier_type, identifier_value, valid_from, valid_to
            )
            VALUES
                (%s, 'FIGI_COMPOSITE', 'BBG000B9XRY4', '2010-01-01', NULL),
                (%s, 'FIGI_COMPOSITE', 'BBG000B9Y5X2', '2010-01-01', NULL)
            """,
            (inst_a, inst_a),
        )

    # Overlapping identical (identifier_type, identifier_value) across instruments -> rejected
    with pytest.raises(errors.ExclusionViolation):
        async with db_conn.transaction(), db_conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO reference.security_identifier (
                    instrument_id, identifier_type, identifier_value, valid_from, valid_to
                )
                VALUES (%s, 'CUSIP', '037833100', '2019-12-31', '2021-01-01')
                """,
                (inst_b,),
            )

    # Same instrument holding two overlapping CUSIPs -> rejected
    with pytest.raises(errors.ExclusionViolation):
        async with db_conn.transaction(), db_conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO reference.security_identifier (
                    instrument_id, identifier_type, identifier_value, valid_from, valid_to
                )
                VALUES (%s, 'CUSIP', '999999999', '2015-01-01', '2016-01-01')
                """,
                (inst_a,),
            )


async def test_listing_identifier_temporal_exclusion(db_conn: AsyncConnection) -> None:
    listing_a = await create_listing(
        db_conn, await create_instrument(db_conn, await create_issuer(db_conn)), exchange="XNAS"
    )
    listing_b = await create_listing(
        db_conn, await create_instrument(db_conn, await create_issuer(db_conn)), exchange="XLON"
    )

    async with db_conn.cursor() as cur:
        await cur.execute(
            """
            INSERT INTO reference.listing_identifier (
                listing_id, identifier_type, identifier_value, valid_from, valid_to
            )
            VALUES (%s, 'SEDOL', '2046251', '2010-01-01', '2020-01-01')
            """,
            (listing_a,),
        )
        # Adjacent reuse on another listing -> allowed
        await cur.execute(
            """
            INSERT INTO reference.listing_identifier (
                listing_id, identifier_type, identifier_value, valid_from, valid_to
            )
            VALUES (%s, 'SEDOL', '2046251', '2020-01-01', NULL)
            """,
            (listing_b,),
        )

    # Overlapping identical (identifier_type, identifier_value) -> rejected
    with pytest.raises(errors.ExclusionViolation):
        async with db_conn.transaction(), db_conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO reference.listing_identifier (
                    listing_id, identifier_type, identifier_value, valid_from, valid_to
                )
                VALUES (%s, 'SEDOL', '2046251', '2018-01-01', '2021-01-01')
                """,
                (listing_b,),
            )

    # Same listing holding two overlapping SEDOLs -> rejected
    with pytest.raises(errors.ExclusionViolation):
        async with db_conn.transaction(), db_conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO reference.listing_identifier (
                    listing_id, identifier_type, identifier_value, valid_from, valid_to
                )
                VALUES (%s, 'SEDOL', '9999999', '2015-01-01', '2016-01-01')
                """,
                (listing_a,),
            )


async def test_invalid_half_open_ranges_rejected(db_conn: AsyncConnection) -> None:
    issuer_id = await create_issuer(db_conn)
    instrument_id = await create_instrument(db_conn, issuer_id)
    listing_id = await create_listing(db_conn, instrument_id, exchange="XNAS")

    bad_ranges = [
        (date(2020, 1, 1), date(2020, 1, 1)),  # empty [d, d)
        (date(2020, 1, 2), date(2020, 1, 1)),  # inverted
    ]

    for valid_from, valid_to in bad_ranges:
        for sql, params in [
            (
                """
                INSERT INTO reference.issuer_history (issuer_id, legal_name, valid_from, valid_to)
                VALUES (%s, 'Bad Range Inc', %s, %s)
                """,
                (issuer_id, valid_from, valid_to),
            ),
            (
                """
                INSERT INTO reference.listing_ticker (
                    listing_id, exchange, ticker, valid_from, valid_to
                )
                VALUES (%s, 'XNAS', 'BAD', %s, %s)
                """,
                (listing_id, valid_from, valid_to),
            ),
            (
                """
                INSERT INTO reference.security_identifier (
                    instrument_id, identifier_type, identifier_value, valid_from, valid_to
                )
                VALUES (%s, 'ISIN', 'US0000000001', %s, %s)
                """,
                (instrument_id, valid_from, valid_to),
            ),
            (
                """
                INSERT INTO reference.listing_identifier (
                    listing_id, identifier_type, identifier_value, valid_from, valid_to
                )
                VALUES (%s, 'RIC', 'BAD.O', %s, %s)
                """,
                (listing_id, valid_from, valid_to),
            ),
        ]:
            with pytest.raises(errors.CheckViolation):
                async with db_conn.transaction(), db_conn.cursor() as cur:
                    await cur.execute(sql, params)
