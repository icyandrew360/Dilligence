"""End-to-end API tests for /api/v1 filings routes and PIT accepted_at filtering."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest

from sw.api.errors import PROBLEM_MEDIA_TYPE

from .conftest import UniqueFactory

pytestmark = pytest.mark.integration


async def _create_issuer(client: httpx.AsyncClient) -> str:
    resp = await client.post("/api/v1/issuers", json={})
    assert resp.status_code == 201
    return resp.json()["issuer_id"]


async def test_filing_crud_duplicate_upsert_and_pit_queries(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    issuer_id = await _create_issuer(client)
    acc_10k = uid.accession("24")
    acc_10q = uid.accession("25")

    # Body-referenced missing issuer_id FK stays 409 foreign_key_violation
    missing_fk = await client.post(
        "/api/v1/filings",
        json={
            "issuer_id": str(uuid4()),
            "accession_number": uid.accession("24"),
            "filing_type": "10-K",
            "filing_date": "2024-11-01",
            "accepted_at": "2024-11-01T16:05:00Z",
        },
    )
    assert missing_fk.status_code == 409
    assert missing_fk.json()["code"] == "foreign_key_violation"

    # Create filing
    create_resp = await client.post(
        "/api/v1/filings",
        json={
            "issuer_id": issuer_id,
            "accession_number": acc_10k,
            "filing_type": "10-k",
            "period_end_date": "2024-09-28",
            "filing_date": "2024-11-01",
            "accepted_at": "2024-11-01T16:05:00Z",
            "source_url": "https://www.sec.gov/Archives/edgar/data/990001/example",
        },
    )
    assert create_resp.status_code == 201
    filing = create_resp.json()
    filing_id = filing["filing_id"]
    assert filing["filing_type"] == "10-K"

    # Duplicate accession_number -> 409 duplicate_entity
    dup_resp = await client.post(
        "/api/v1/filings",
        json={
            "issuer_id": issuer_id,
            "accession_number": acc_10k,
            "filing_type": "10-K",
            "filing_date": "2024-11-01",
            "accepted_at": "2024-11-01T16:05:00Z",
        },
    )
    assert dup_resp.status_code == 409
    assert dup_resp.json()["code"] == "duplicate_entity"

    # Lookup by ID and by accession
    assert (await client.get(f"/api/v1/filings/{filing_id}")).status_code == 200
    by_acc = await client.get(f"/api/v1/filings/by-accession/{acc_10k}")
    assert by_acc.status_code == 200
    assert by_acc.json()["filing_id"] == filing_id

    # PATCH filing
    patch_resp = await client.patch(
        f"/api/v1/filings/{filing_id}",
        json={"source_url": "https://www.sec.gov/Archives/edgar/data/990001/updated"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["source_url"].endswith("/updated")

    # Idempotent PUT upsert: 201 on insert, 200 on update
    put_create = await client.put(
        f"/api/v1/filings/by-accession/{acc_10q}",
        json={
            "issuer_id": issuer_id,
            "filing_type": "10-Q",
            "period_end_date": "2024-12-28",
            "filing_date": "2025-01-31",
            "accepted_at": "2025-01-31T21:15:00Z",
        },
    )
    assert put_create.status_code == 201
    assert put_create.json()["created"] is True

    put_update = await client.put(
        f"/api/v1/filings/by-accession/{acc_10q}",
        json={
            "issuer_id": issuer_id,
            "filing_type": "10-Q",
            "period_end_date": "2024-12-28",
            "filing_date": "2025-01-31",
            "accepted_at": "2025-01-31T21:15:00Z",
            "source_url": "https://www.sec.gov/Archives/edgar/data/990001/q1",
        },
    )
    assert put_update.status_code == 200
    assert put_update.json()["created"] is False
    assert put_update.json()["filing"]["source_url"].endswith("/q1")

    # PIT query with bare YYYY-MM-DD (end-of-day UTC)
    as_of_date = await client.get(
        f"/api/v1/issuers/{issuer_id}/filings",
        params={"as_of": "2024-11-01"},
    )
    assert as_of_date.status_code == 200
    assert as_of_date.headers["x-total-count"] == "1"
    assert [f["accession_number"] for f in as_of_date.json()] == [acc_10k]

    # PIT query with intraday aware ISO-8601 timestamp (before 16:05Z excludes 10-K)
    before_accept = await client.get(
        f"/api/v1/issuers/{issuer_id}/filings",
        params={"as_of": "2024-11-01T15:00:00Z"},
    )
    assert before_accept.status_code == 200
    assert before_accept.headers["x-total-count"] == "0"
    assert before_accept.json() == []

    # Naive datetime rejected -> 422 ProblemDetail
    naive_resp = await client.get(
        f"/api/v1/issuers/{issuer_id}/filings",
        params={"as_of": "2024-11-01T15:00:00"},
    )
    assert naive_resp.status_code == 422
    assert naive_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert naive_resp.json()["code"] == "validation_error"

    # Whitespace-only accession_number / filing_type rejected at FastAPI boundary -> 422
    ws_acc = await client.get("/api/v1/filings/by-accession/%20")
    assert ws_acc.status_code == 422
    assert ws_acc.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)

    ws_ft = await client.get(
        f"/api/v1/issuers/{issuer_id}/filings",
        params={"filing_type": "   "},
    )
    assert ws_ft.status_code == 422
    assert ws_ft.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)

    # Filing type filter + pagination + X-Total-Count header (including offset >= total)
    only_10q = await client.get(
        f"/api/v1/issuers/{issuer_id}/filings",
        params={"filing_type": "10-q", "limit": 10, "offset": 0},
    )
    assert only_10q.status_code == 200
    assert only_10q.headers["x-total-count"] == "1"
    assert len(only_10q.json()) == 1
    assert only_10q.json()[0]["filing_type"] == "10-Q"

    paged_filings = await client.get(
        f"/api/v1/issuers/{issuer_id}/filings",
        params={"limit": 1, "offset": 0},
    )
    assert paged_filings.status_code == 200
    assert paged_filings.headers["x-total-count"] == "2"
    assert len(paged_filings.json()) == 1

    past_end_filings = await client.get(
        f"/api/v1/issuers/{issuer_id}/filings",
        params={"limit": 10, "offset": 5},
    )
    assert past_end_filings.status_code == 200
    assert past_end_filings.headers["x-total-count"] == "2"
    assert past_end_filings.json() == []

    # Missing issuer / accession -> 404
    assert (await client.get(f"/api/v1/issuers/{uuid4()}/filings")).status_code == 404
    assert (await client.get(f"/api/v1/filings/by-accession/{uid.accession('99')}")).status_code == 404
