"""End-to-end API tests for /api/v1/issuers and issuer_history routes."""

from __future__ import annotations

from uuid import uuid4

import httpx

from sw.api.errors import PROBLEM_MEDIA_TYPE


async def test_issuer_crud_and_strict_schema(client: httpx.AsyncClient) -> None:
    resp = await client.post("/api/v1/issuers", json={"status": "active"})
    assert resp.status_code == 201
    issuer = resp.json()
    issuer_id = issuer["issuer_id"]
    assert issuer["status"] == "active"

    # Fetch by ID
    get_resp = await client.get(f"/api/v1/issuers/{issuer_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["issuer_id"] == issuer_id

    # Partial update
    patch_resp = await client.patch(
        f"/api/v1/issuers/{issuer_id}",
        json={"status": "merged"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["status"] == "merged"

    # Unknown field rejected by extra="forbid"
    bad_resp = await client.patch(
        f"/api/v1/issuers/{issuer_id}",
        json={"status": "active", "unexpected": True},
    )
    assert bad_resp.status_code == 422

    # Missing issuer returns RFC 9457 404
    missing = await client.get(f"/api/v1/issuers/{uuid4()}")
    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert missing.json()["code"] == "entity_not_found"


async def test_issuer_with_history_transitions_and_overlap_conflict(
    client: httpx.AsyncClient,
) -> None:
    create_resp = await client.post(
        "/api/v1/issuers/with-history",
        json={
            "status": "active",
            "history": {
                "legal_name": "Facebook, Inc.",
                "cik": "0001326801",
                "country": "us",
                "valid_from": "2012-05-18",
            },
        },
    )
    assert create_resp.status_code == 201
    bundle = create_resp.json()
    issuer_id = bundle["issuer"]["issuer_id"]
    assert bundle["history"]["legal_name"] == "Facebook, Inc."
    assert bundle["history"]["country"] == "US"
    assert bundle["history"]["valid_to"] is None

    # Active history endpoint
    active_resp = await client.get(f"/api/v1/issuers/{issuer_id}/history/active")
    assert active_resp.status_code == 200
    assert active_resp.json()["legal_name"] == "Facebook, Inc."

    # Overlapping interval triggers PostgreSQL EXCLUDE USING gist -> 409 Conflict
    overlap_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/history",
        json={
            "legal_name": "Conflicting Name",
            "cik": "0001326801",
            "country": "US",
            "valid_from": "2020-01-01",
        },
    )
    assert overlap_resp.status_code == 409
    assert overlap_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    overlap_body = overlap_resp.json()
    assert overlap_body["code"] == "temporal_overlap"
    assert overlap_body["constraint"]

    # Clean atomic transition (rename to Meta Platforms, Inc.)
    trans_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/history/transition",
        json={
            "legal_name": "Meta Platforms, Inc.",
            "cik": "0001326801",
            "country": "US",
            "effective_date": "2021-10-28",
        },
    )
    assert trans_resp.status_code == 200
    trans_body = trans_resp.json()
    assert trans_body["changed"] is True
    assert trans_body["closed"]["valid_to"] == "2021-10-28"
    assert trans_body["opened"]["legal_name"] == "Meta Platforms, Inc."

    # Idempotent repeat transition returns changed=False
    noop_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/history/transition",
        json={
            "legal_name": "Meta Platforms, Inc.",
            "cik": "0001326801",
            "country": "US",
            "effective_date": "2022-01-01",
        },
    )
    assert noop_resp.status_code == 200
    assert noop_resp.json()["changed"] is False

    # PIT history queries
    hist_old = await client.get(
        f"/api/v1/issuers/{issuer_id}/history",
        params={"as_of": "2020-06-01"},
    )
    assert hist_old.status_code == 200
    assert [row["legal_name"] for row in hist_old.json()] == ["Facebook, Inc."]

    hist_new = await client.get(
        f"/api/v1/issuers/{issuer_id}/history",
        params={"as_of": "2022-06-01"},
    )
    assert hist_new.status_code == 200
    assert [row["legal_name"] for row in hist_new.json()] == ["Meta Platforms, Inc."]

    # Close active history
    close_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/history/close",
        json={"valid_to": "2025-01-01"},
    )
    assert close_resp.status_code == 200
    assert close_resp.json()["valid_to"] == "2025-01-01"

    # Active history now 404, and closing again returns 409 temporal_validation_error
    assert (await client.get(f"/api/v1/issuers/{issuer_id}/history/active")).status_code == 404
    reclose = await client.post(
        f"/api/v1/issuers/{issuer_id}/history/close",
        json={"valid_to": "2026-01-01"},
    )
    assert reclose.status_code == 409
    assert reclose.json()["code"] == "temporal_validation_error"


async def test_issuer_nested_404_and_fk_conflict(client: httpx.AsyncClient) -> None:
    missing_id = uuid4()
    assert (await client.get(f"/api/v1/issuers/{missing_id}/history")).status_code == 404

    fk_resp = await client.post(
        f"/api/v1/issuers/{missing_id}/history",
        json={"legal_name": "Ghost Co", "valid_from": "2020-01-01"},
    )
    assert fk_resp.status_code == 409
    assert fk_resp.json()["code"] == "foreign_key_violation"
