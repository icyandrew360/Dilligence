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


async def test_bulk_upsert_filings_additive_enrichment_noop_and_mismatches(
    uow: SecurityMasterUnitOfWork,
) -> None:
    issuer_a = await uow.issuers.create_issuer()
    issuer_b = await uow.issuers.create_issuer()

    # Empty batch is a clean no-op
    empty_res = await uow.filings.bulk_upsert_filings([])
    assert (empty_res.inserted, empty_res.updated, empty_res.noop, empty_res.mismatches) == (
        0,
        0,
        0,
        (),
    )

    acc_1 = "0000320193-24-900001"
    acc_2 = "0000320193-24-900002"
    ts_1 = datetime(2024, 5, 3, 16, 15, tzinfo=UTC)
    ts_2 = datetime(2024, 8, 2, 16, 30, tzinfo=UTC)

    # 1. Insert 2 filings (with an in-batch duplicate accession deduplicated cleanly)
    res1 = await uow.filings.bulk_upsert_filings(
        [
            FilingCreate(
                issuer_id=issuer_a.issuer_id,
                accession_number=acc_2,
                filing_type="10-Q",
                period_end_date=None,
                filing_date=date(2024, 8, 2),
                accepted_at=ts_2,
                source_url=None,
            ),
            FilingCreate(
                issuer_id=issuer_a.issuer_id,
                accession_number=acc_1,
                filing_type="10-Q",
                period_end_date=date(2024, 3, 30),
                filing_date=date(2024, 5, 3),
                accepted_at=ts_1,
                source_url="https://www.sec.gov/Archives/edgar/data/320193/orig.htm",
            ),
            FilingCreate(
                issuer_id=issuer_a.issuer_id,
                accession_number=acc_1,
                filing_type="10-Q",
                period_end_date=date(2024, 3, 30),
                filing_date=date(2024, 5, 3),
                accepted_at=ts_1,
                source_url="https://www.sec.gov/Archives/edgar/data/320193/dup.htm",
            ),
        ]
    )
    assert res1.inserted == 2
    assert res1.updated == 0
    assert res1.noop == 0
    assert res1.mismatches == ()

    before_1 = await uow.filings.get_by_accession(acc_1)
    assert before_1 is not None

    # 2. Second batch: acc_1 is identical (noop, zero updated_at churn),
    #    acc_2 enriches NULL period_end_date + source_url (updated),
    #    acc_3 is brand new (inserted).
    acc_3 = "0000320193-24-900003"
    res2 = await uow.filings.bulk_upsert_filings(
        [
            FilingCreate(
                issuer_id=issuer_a.issuer_id,
                accession_number=acc_1,
                filing_type="10-Q",
                period_end_date=date(2024, 3, 30),
                filing_date=date(2024, 5, 3),
                accepted_at=ts_1,
                source_url="https://www.sec.gov/Archives/edgar/data/320193/orig.htm",
            ),
            FilingCreate(
                issuer_id=issuer_a.issuer_id,
                accession_number=acc_2,
                filing_type="10-Q",
                period_end_date=date(2024, 6, 29),
                filing_date=date(2024, 8, 2),
                accepted_at=ts_2,
                source_url="https://www.sec.gov/Archives/edgar/data/320193/q3.htm",
            ),
            FilingCreate(
                issuer_id=issuer_a.issuer_id,
                accession_number=acc_3,
                filing_type="10-K",
                period_end_date=date(2024, 9, 28),
                filing_date=date(2024, 11, 1),
                accepted_at=datetime(2024, 11, 1, 16, 30, tzinfo=UTC),
            ),
        ]
    )
    assert res2.inserted == 1
    assert res2.updated == 1
    assert res2.noop == 1
    assert res2.mismatches == ()

    after_1 = await uow.filings.get_by_accession(acc_1)
    after_2 = await uow.filings.get_by_accession(acc_2)
    assert after_1 is not None and after_1.updated_at == before_1.updated_at
    assert after_2 is not None
    assert after_2.period_end_date == date(2024, 6, 29)
    assert after_2.source_url == "https://www.sec.gov/Archives/edgar/data/320193/q3.htm"

    # 3. Immutable mismatch on issuer_id (co-registrant) AND on accepted_at -> preserved & reported!
    res3 = await uow.filings.bulk_upsert_filings(
        [
            FilingCreate(
                issuer_id=issuer_b.issuer_id,
                accession_number=acc_1,
                filing_type="10-Q",
                filing_date=date(2024, 5, 3),
                accepted_at=ts_1,
            ),
            FilingCreate(
                issuer_id=issuer_a.issuer_id,
                accession_number=acc_2,
                filing_type="10-Q",
                filing_date=date(2024, 8, 2),
                accepted_at=datetime(2024, 8, 2, 18, 0, tzinfo=UTC),
            ),
        ]
    )
    assert res3.inserted == 0
    assert res3.updated == 0
    assert res3.noop == 0
    assert len(res3.mismatches) == 2
    by_acc = {m.accession_number: m for m in res3.mismatches}
    assert by_acc[acc_1].existing_issuer_id == issuer_a.issuer_id
    assert by_acc[acc_1].incoming_issuer_id == issuer_b.issuer_id
    assert by_acc[acc_2].existing_accepted_at == ts_2
    assert by_acc[acc_2].incoming_accepted_at == datetime(2024, 8, 2, 18, 0, tzinfo=UTC)

    # Confirm original immutable fields were preserved untouched.
    check_1 = await uow.filings.get_by_accession(acc_1)
    check_2 = await uow.filings.get_by_accession(acc_2)
    assert check_1 is not None and check_1.issuer_id == issuer_a.issuer_id
    assert check_2 is not None and check_2.accepted_at == ts_2
