"""Tests for updated_at BEFORE UPDATE triggers across all Security Master tables."""

from __future__ import annotations

from datetime import UTC, datetime

from psycopg import AsyncConnection

PAST_TS = datetime(2020, 1, 1, 0, 0, 0, tzinfo=UTC)


async def test_updated_at_triggers_fire_on_all_tables(db_conn: AsyncConnection) -> None:
    async with db_conn.cursor() as cur:
        # 1. issuer
        await cur.execute(
            """
            INSERT INTO reference.issuer (status, created_at, updated_at)
            VALUES ('active', %s, %s)
            RETURNING issuer_id
            """,
            (PAST_TS, PAST_TS),
        )
        issuer_id = (await cur.fetchone())[0]
        await cur.execute(
            """
            UPDATE reference.issuer SET status = 'inactive'
            WHERE issuer_id = %s
            RETURNING created_at, updated_at
            """,
            (issuer_id,),
        )
        created_at, updated_at = await cur.fetchone()
        assert created_at == PAST_TS and updated_at > PAST_TS

        # 2. issuer_history
        await cur.execute(
            """
            INSERT INTO reference.issuer_history (
                issuer_id, legal_name, valid_from, created_at, updated_at
            )
            VALUES (%s, 'Acme Corp', '2020-01-01', %s, %s)
            RETURNING issuer_history_id
            """,
            (issuer_id, PAST_TS, PAST_TS),
        )
        history_id = (await cur.fetchone())[0]
        await cur.execute(
            """
            UPDATE reference.issuer_history SET country = 'US'
            WHERE issuer_history_id = %s
            RETURNING created_at, updated_at
            """,
            (history_id,),
        )
        created_at, updated_at = await cur.fetchone()
        assert created_at == PAST_TS and updated_at > PAST_TS

        # 3. instrument
        await cur.execute(
            """
            INSERT INTO reference.instrument (
                issuer_id, security_type, created_at, updated_at
            )
            VALUES (%s, 'common_stock', %s, %s)
            RETURNING instrument_id
            """,
            (issuer_id, PAST_TS, PAST_TS),
        )
        instrument_id = (await cur.fetchone())[0]
        await cur.execute(
            """
            UPDATE reference.instrument SET share_class = 'Class A'
            WHERE instrument_id = %s
            RETURNING created_at, updated_at
            """,
            (instrument_id,),
        )
        created_at, updated_at = await cur.fetchone()
        assert created_at == PAST_TS and updated_at > PAST_TS

        # 4. instrument_lineage
        await cur.execute(
            """
            INSERT INTO reference.instrument_lineage (
                predecessor_instrument_id, event_type, effective_date, created_at, updated_at
            )
            VALUES (%s, 'bankruptcy', '2024-01-01', %s, %s)
            RETURNING lineage_id
            """,
            (instrument_id, PAST_TS, PAST_TS),
        )
        lineage_id = (await cur.fetchone())[0]
        await cur.execute(
            """
            UPDATE reference.instrument_lineage SET notes = 'Chapter 7 liquidation'
            WHERE lineage_id = %s
            RETURNING created_at, updated_at
            """,
            (lineage_id,),
        )
        created_at, updated_at = await cur.fetchone()
        assert created_at == PAST_TS and updated_at > PAST_TS

        # 5. listing
        await cur.execute(
            """
            INSERT INTO reference.listing (
                instrument_id, exchange, currency, created_at, updated_at
            )
            VALUES (%s, 'XNAS', 'USD', %s, %s)
            RETURNING listing_id
            """,
            (instrument_id, PAST_TS, PAST_TS),
        )
        listing_id = (await cur.fetchone())[0]
        await cur.execute(
            """
            UPDATE reference.listing SET status = 'suspended'
            WHERE listing_id = %s
            RETURNING created_at, updated_at
            """,
            (listing_id,),
        )
        created_at, updated_at = await cur.fetchone()
        assert created_at == PAST_TS and updated_at > PAST_TS

        # 6. listing_ticker
        await cur.execute(
            """
            INSERT INTO reference.listing_ticker (
                listing_id, exchange, ticker, valid_from, created_at, updated_at
            )
            VALUES (%s, 'XNAS', 'ACME', '2020-01-01', %s, %s)
            RETURNING listing_ticker_id
            """,
            (listing_id, PAST_TS, PAST_TS),
        )
        listing_ticker_id = (await cur.fetchone())[0]
        await cur.execute(
            """
            UPDATE reference.listing_ticker SET valid_to = '2024-01-01'
            WHERE listing_ticker_id = %s
            RETURNING created_at, updated_at
            """,
            (listing_ticker_id,),
        )
        created_at, updated_at = await cur.fetchone()
        assert created_at == PAST_TS and updated_at > PAST_TS

        # 7. security_identifier
        await cur.execute(
            """
            INSERT INTO reference.security_identifier (
                instrument_id, identifier_type, identifier_value, valid_from,
                created_at, updated_at
            )
            VALUES (%s, 'ISIN', 'US0000000002', '2020-01-01', %s, %s)
            RETURNING identifier_id
            """,
            (instrument_id, PAST_TS, PAST_TS),
        )
        sec_id = (await cur.fetchone())[0]
        await cur.execute(
            """
            UPDATE reference.security_identifier SET valid_to = '2024-01-01'
            WHERE identifier_id = %s
            RETURNING created_at, updated_at
            """,
            (sec_id,),
        )
        created_at, updated_at = await cur.fetchone()
        assert created_at == PAST_TS and updated_at > PAST_TS

        # 8. listing_identifier
        await cur.execute(
            """
            INSERT INTO reference.listing_identifier (
                listing_id, identifier_type, identifier_value, valid_from,
                created_at, updated_at
            )
            VALUES (%s, 'RIC', 'ACME.O', '2020-01-01', %s, %s)
            RETURNING listing_identifier_id
            """,
            (listing_id, PAST_TS, PAST_TS),
        )
        list_ident_id = (await cur.fetchone())[0]
        await cur.execute(
            """
            UPDATE reference.listing_identifier SET valid_to = '2024-01-01'
            WHERE listing_identifier_id = %s
            RETURNING created_at, updated_at
            """,
            (list_ident_id,),
        )
        created_at, updated_at = await cur.fetchone()
        assert created_at == PAST_TS and updated_at > PAST_TS

        # 9. filing
        await cur.execute(
            """
            INSERT INTO reference.filing (
                issuer_id, accession_number, filing_type, filing_date, accepted_at,
                created_at, updated_at
            )
            VALUES (
                %s, '0000000001-24-000001', '8-K', '2024-01-02', '2024-01-02T12:00:00Z', %s, %s
            )
            RETURNING filing_id
            """,
            (issuer_id, PAST_TS, PAST_TS),
        )
        filing_id = (await cur.fetchone())[0]
        await cur.execute(
            """
            UPDATE reference.filing SET source_url = 'https://www.sec.gov/Archives/example'
            WHERE filing_id = %s
            RETURNING created_at, updated_at
            """,
            (filing_id,),
        )
        created_at, updated_at = await cur.fetchone()
        assert created_at == PAST_TS and updated_at > PAST_TS
