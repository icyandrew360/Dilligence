"""Integration tests for FilingRepository (reference.filing)."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from sw.security_master.domain.exceptions import DuplicateEntityError, EntityNotFoundError
from sw.security_master.domain.models import FilingCreate, FilingUpdate
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork


async def test_filing_crud_upsert_and_point_in_time_queries(
    uow: SecurityMasterUnitOfWork,
) -> None:
    issuer = await uow.issuers.create_issuer()

    f1 = await uow.filings.create_filing(
        FilingCreate(
            issuer_id=issuer.issuer_id,
            accession_number="0000320193-24-000001",
            filing_type="10-q",
            period_end_date=date(2024, 3, 30),
            filing_date=date(2024, 5, 3),
            accepted_at=datetime(2024, 5, 3, 16, 15, tzinfo=UTC),
            source_url="https://www.sec.gov/Archives/edgar/data/320193/q2.htm",
        )
    )
    assert f1.filing_type == "10-Q"
    assert await uow.filings.get_by_accession(" 0000320193-24-000001 ") == f1

    # Duplicate accession on create -> DuplicateEntityError
    with pytest.raises(DuplicateEntityError) as exc_dup:
        async with uow.savepoint():
            await uow.filings.create_filing(
                FilingCreate(
                    issuer_id=issuer.issuer_id,
                    accession_number="0000320193-24-000001",
                    filing_type="10-Q",
                    filing_date=date(2024, 5, 3),
                    accepted_at=datetime(2024, 5, 3, 16, 15, tzinfo=UTC),
                )
            )
    assert exc_dup.value.constraint_name == "uq_filing_accession_number"

    # Idempotent upsert: new accession -> created=True; existing accession -> created=False
    f2, created_new = await uow.filings.upsert_filing_by_accession(
        FilingCreate(
            issuer_id=issuer.issuer_id,
            accession_number="0000320193-24-000002",
            filing_type="10-k",
            period_end_date=date(2024, 9, 28),
            filing_date=date(2024, 11, 1),
            accepted_at=datetime(2024, 11, 1, 16, 30, tzinfo=UTC),
        )
    )
    assert created_new is True
    assert f2.filing_type == "10-K"

    f2_updated, created_again = await uow.filings.upsert_filing_by_accession(
        FilingCreate(
            issuer_id=issuer.issuer_id,
            accession_number="0000320193-24-000002",
            filing_type="10-K",
            period_end_date=date(2024, 9, 28),
            filing_date=date(2024, 11, 1),
            accepted_at=datetime(2024, 11, 1, 16, 30, tzinfo=UTC),
            source_url="https://www.sec.gov/Archives/edgar/data/320193/10k.htm",
        )
    )
    assert created_again is False
    assert f2_updated.filing_id == f2.filing_id
    assert f2_updated.source_url == "https://www.sec.gov/Archives/edgar/data/320193/10k.htm"

    # Partial update clearing nullable period_end_date
    patched = await uow.filings.update_filing(
        f1.filing_id,
        FilingUpdate(period_end_date=None),
    )
    assert patched.period_end_date is None

    with pytest.raises(EntityNotFoundError):
        await uow.filings.update_filing(uuid4(), FilingUpdate(filing_type="8-K"))

    # Point-in-time listing prevents look-ahead bias
    before_10k = await uow.filings.list_by_issuer(
        issuer.issuer_id,
        as_of=datetime(2024, 11, 1, 16, 29, 59, tzinfo=UTC),
    )
    assert [f.accession_number for f in before_10k] == ["0000320193-24-000001"]

    at_10k = await uow.filings.list_by_issuer(
        issuer.issuer_id,
        as_of=datetime(2024, 11, 1, 16, 30, tzinfo=UTC),
    )
    assert [f.accession_number for f in at_10k] == [
        "0000320193-24-000002",
        "0000320193-24-000001",
    ]

    # Case-insensitive filing_type filter
    only_10k = await uow.filings.list_by_issuer(issuer.issuer_id, filing_type="10-k")
    assert [f.accession_number for f in only_10k] == ["0000320193-24-000002"]

    # Naive datetime rejected for point-in-time as_of
    with pytest.raises(ValueError, match="timezone-aware"):
        await uow.filings.list_by_issuer(issuer.issuer_id, as_of=datetime(2024, 11, 1, 16, 30))
