"""Tests for foreign key and composite foreign key enforcement."""

from __future__ import annotations

from uuid import uuid4

import pytest
from psycopg import AsyncConnection, errors

from .conftest import create_instrument, create_issuer, create_listing


async def test_invalid_foreign_keys_rejected(db_conn: AsyncConnection) -> None:
    missing_id = uuid4()
    issuer_id = await create_issuer(db_conn)
    instrument_id = await create_instrument(db_conn, issuer_id)
    listing_id = await create_listing(db_conn, instrument_id, exchange="XNAS")

    invalid_inserts: list[tuple[str, tuple]] = [
        (
            """
            INSERT INTO reference.issuer_history (issuer_id, legal_name, valid_from)
            VALUES (%s, 'Ghost Corp', '2020-01-01')
            """,
            (missing_id,),
        ),
        (
            """
            INSERT INTO reference.instrument (issuer_id, security_type)
            VALUES (%s, 'common_stock')
            """,
            (missing_id,),
        ),
        (
            """
            INSERT INTO reference.instrument_lineage (
                predecessor_instrument_id, successor_instrument_id, event_type, effective_date
            )
            VALUES (%s, %s, 'merger', '2022-01-01')
            """,
            (missing_id, instrument_id),
        ),
        (
            """
            INSERT INTO reference.instrument_lineage (
                predecessor_instrument_id, successor_instrument_id, event_type, effective_date
            )
            VALUES (%s, %s, 'merger', '2022-01-01')
            """,
            (instrument_id, missing_id),
        ),
        (
            """
            INSERT INTO reference.listing (instrument_id, exchange, currency)
            VALUES (%s, 'XNAS', 'USD')
            """,
            (missing_id,),
        ),
        # Nonexistent listing_id on listing_ticker
        (
            """
            INSERT INTO reference.listing_ticker (listing_id, exchange, ticker, valid_from)
            VALUES (%s, 'XNAS', 'GHOST', '2020-01-01')
            """,
            (missing_id,),
        ),
        # Composite FK mismatch: valid listing_id (on XNAS), wrong exchange (XNYS)
        (
            """
            INSERT INTO reference.listing_ticker (listing_id, exchange, ticker, valid_from)
            VALUES (%s, 'XNYS', 'AAPL', '2020-01-01')
            """,
            (listing_id,),
        ),
        (
            """
            INSERT INTO reference.security_identifier (
                instrument_id, identifier_type, identifier_value, valid_from
            )
            VALUES (%s, 'ISIN', 'US0378331005', '2020-01-01')
            """,
            (missing_id,),
        ),
        (
            """
            INSERT INTO reference.listing_identifier (
                listing_id, identifier_type, identifier_value, valid_from
            )
            VALUES (%s, 'SEDOL', '2046251', '2020-01-01')
            """,
            (missing_id,),
        ),
        (
            """
            INSERT INTO reference.filing (
                issuer_id, accession_number, filing_type, filing_date, accepted_at
            )
            VALUES (%s, '0000320193-24-000123', '10-K', '2024-11-01', '2024-11-01T16:30:00Z')
            """,
            (missing_id,),
        ),
    ]

    for sql, params in invalid_inserts:
        with pytest.raises(errors.ForeignKeyViolation):
            async with db_conn.transaction(), db_conn.cursor() as cur:
                await cur.execute(sql, params)
