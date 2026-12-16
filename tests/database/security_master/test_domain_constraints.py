"""Tests for domain uniqueness and check constraints in the Security Master schema."""

from __future__ import annotations

import pytest
from psycopg import AsyncConnection, errors

from .conftest import create_instrument, create_issuer, create_listing


async def test_domain_uniqueness_and_check_constraints(db_conn: AsyncConnection) -> None:
    issuer_id = await create_issuer(db_conn)
    inst_primary = await create_instrument(db_conn, issuer_id, is_primary=True)

    # Second primary instrument for same issuer -> rejected
    with pytest.raises(errors.UniqueViolation):
        async with db_conn.transaction():
            await create_instrument(db_conn, issuer_id, is_primary=True)

    # Primary listing uniqueness per instrument
    await create_listing(db_conn, inst_primary, exchange="XNAS", is_primary=True)
    with pytest.raises(errors.UniqueViolation):
        async with db_conn.transaction():
            await create_listing(db_conn, inst_primary, exchange="XNYS", is_primary=True)

    # Instrument lineage: liquidation (NULL successor) allowed, self-edge rejected
    async with db_conn.cursor() as cur:
        await cur.execute(
            """
            INSERT INTO reference.instrument_lineage (
                predecessor_instrument_id, successor_instrument_id, event_type, effective_date
            )
            VALUES (%s, NULL, 'bankruptcy', '2024-01-15')
            """,
            (inst_primary,),
        )
    with pytest.raises(errors.CheckViolation):
        async with db_conn.transaction(), db_conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO reference.instrument_lineage (
                    predecessor_instrument_id, successor_instrument_id,
                    event_type, effective_date
                )
                VALUES (%s, %s, 'conversion', '2024-01-15')
                """,
                (inst_primary, inst_primary),
            )

    # Filing accession_number uniqueness
    async with db_conn.cursor() as cur:
        await cur.execute(
            """
            INSERT INTO reference.filing (
                issuer_id, accession_number, filing_type, filing_date, accepted_at
            )
            VALUES (%s, '0000320193-24-000001', '10-K', '2024-11-01', '2024-11-01T16:30:00Z')
            """,
            (issuer_id,),
        )
    with pytest.raises(errors.UniqueViolation):
        async with db_conn.transaction(), db_conn.cursor() as cur:
            await cur.execute(
                """
                INSERT INTO reference.filing (
                    issuer_id, accession_number, filing_type, filing_date, accepted_at
                )
                VALUES (%s, '0000320193-24-000001', '10-K', '2024-11-01', '2024-11-01T16:30:00Z')
                """,
                (issuer_id,),
            )
