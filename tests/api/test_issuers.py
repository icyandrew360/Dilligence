"""End-to-end API tests for /api/v1/issuers and issuer_history routes."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest

from sw.api.errors import PROBLEM_MEDIA_TYPE

from .conftest import UniqueFactory

pytestmark = pytest.mark.integration


async def test_issuer_crud_patch_edge_cases_and_strict_schema(
    client: httpx.AsyncClient,
) -> None:
    resp = await client.post("/api/v1/issuers", json={"status": "active"})
    assert resp.status_code == 201
    issuer = resp.json()
    issuer_id = issuer["issuer_id"]
    assert issuer["status"] == "active"

    # Fetch by ID
    get_resp = await client.get(f"/api/v1/issuers/{issuer_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["issuer_id"] == issuer_id

    # Empty {} no-op PATCH returns 200 unchanged
    noop_patch = await client.patch(f"/api/v1/issuers/{issuer_id}", json={})
    assert noop_patch.status_code == 200
    assert noop_patch.json()["status"] == "active"

    # Explicit null on non-nullable status -> 422 RFC 9457
    null_patch = await client.patch(f"/api/v1/issuers/{issuer_id}", json={"status": None})
    assert null_patch.status_code == 422
    assert null_patch.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert null_patch.json()["code"] == "validation_error"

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
    assert bad_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)

    # Missing issuer returns RFC 9457 404
    missing = await client.get(f"/api/v1/issuers/{uuid4()}")
    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert missing.json()["code"] == "entity_not_found"


async def test_issuer_list_search_and_direct_history_post(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    cik = uid.cik()
    unique_name = f"Orbit Analytics {cik}"

    # Create bare issuer, then add history via POST /issuers/{issuer_id}/history (201 happy path)
    issuer_resp = await client.post("/api/v1/issuers", json={"status": "active"})
    assert issuer_resp.status_code == 201
    issuer_id = issuer_resp.json()["issuer_id"]

    # require_active=True fails when issuer has no active history yet
    req_active_fail = await client.post(
        f"/api/v1/issuers/{issuer_id}/history/transition",
        json={
            "legal_name": unique_name,
            "effective_date": "2020-01-01",
            "require_active": True,
        },
    )
    assert req_active_fail.status_code == 409
    assert req_active_fail.json()["code"] == "temporal_validation_error"

    # Happy path POST /api/v1/issuers/{issuer_id}/history
    hist_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/history",
        json={
            "legal_name": unique_name,
            "cik": cik,
            "country": "gb",
            "valid_from": "2019-01-01",
        },
    )
    assert hist_resp.status_code == 201
    hist = hist_resp.json()
    assert hist["issuer_id"] == issuer_id
    assert hist["legal_name"] == unique_name
    assert hist["country"] == "GB"

    # GET /api/v1/issuers search by legal_name, CIK, country, and status
    by_name = await client.get(
        "/api/v1/issuers",
        params={"q": f"orbit analytics {cik}", "country": "gb", "status": "active"},
    )
    assert by_name.status_code == 200
    assert [row["issuer_id"] for row in by_name.json()] == [issuer_id]

    by_cik = await client.get("/api/v1/issuers", params={"q": cik})
    assert by_cik.status_code == 200
    assert [row["issuer_id"] for row in by_cik.json()] == [issuer_id]

    # PIT filter excludes before valid_from
    before_valid = await client.get(
        "/api/v1/issuers",
        params={"q": cik, "as_of": "2018-12-31"},
    )
    assert before_valid.status_code == 200
    assert before_valid.json() == []

    # Whitespace search rejected at FastAPI boundary -> 422
    bad_q = await client.get("/api/v1/issuers", params={"q": "   "})
    assert bad_q.status_code == 422
    assert bad_q.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)


async def test_issuer_with_history_transitions_and_overlap_conflict(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    cik = uid.cik()
    create_resp = await client.post(
        "/api/v1/issuers/with-history",
        json={
            "status": "active",
            "history": {
                "legal_name": f"Legacy Social {cik}",
                "cik": cik,
                "country": "us",
                "valid_from": "2012-05-18",
            },
        },
    )
    assert create_resp.status_code == 201
    bundle = create_resp.json()
    issuer_id = bundle["issuer"]["issuer_id"]
    assert bundle["history"]["legal_name"] == f"Legacy Social {cik}"
    assert bundle["history"]["country"] == "US"
    assert bundle["history"]["valid_to"] is None

    # Active history endpoint
    active_resp = await client.get(f"/api/v1/issuers/{issuer_id}/history/active")
    assert active_resp.status_code == 200
    assert active_resp.json()["legal_name"] == f"Legacy Social {cik}"

    # Overlapping interval triggers PostgreSQL EXCLUDE USING gist -> 409 Conflict
    overlap_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/history",
        json={
            "legal_name": "Conflicting Name",
            "cik": cik,
            "country": "US",
            "valid_from": "2020-01-01",
        },
    )
    assert overlap_resp.status_code == 409
    assert overlap_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    overlap_body = overlap_resp.json()
    assert overlap_body["code"] == "temporal_overlap"
    assert overlap_body["constraint"]

    # Clean atomic transition with require_active=True
    trans_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/history/transition",
        json={
            "legal_name": f"Rebranded Platforms {cik}",
            "cik": cik,
            "country": "US",
            "effective_date": "2021-10-28",
            "require_active": True,
        },
    )
    assert trans_resp.status_code == 200
    trans_body = trans_resp.json()
    assert trans_body["changed"] is True
    assert trans_body["closed"]["valid_to"] == "2021-10-28"
    assert trans_body["opened"]["legal_name"] == f"Rebranded Platforms {cik}"

    # Idempotent repeat transition returns changed=False
    noop_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/history/transition",
        json={
            "legal_name": f"Rebranded Platforms {cik}",
            "cik": cik,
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
    assert [row["legal_name"] for row in hist_old.json()] == [f"Legacy Social {cik}"]

    hist_new = await client.get(
        f"/api/v1/issuers/{issuer_id}/history",
        params={"as_of": "2022-06-01"},
    )
    assert hist_new.status_code == 200
    assert [row["legal_name"] for row in hist_new.json()] == [f"Rebranded Platforms {cik}"]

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


async def test_issuer_nested_missing_parent_consistently_returns_404(
    client: httpx.AsyncClient,
) -> None:
    missing_id = uuid4()
    get_resp = await client.get(f"/api/v1/issuers/{missing_id}/history")
    assert get_resp.status_code == 404
    assert get_resp.json()["code"] == "entity_not_found"

    post_resp = await client.post(
        f"/api/v1/issuers/{missing_id}/history",
        json={"legal_name": "Ghost Co", "valid_from": "2020-01-01"},
    )
    assert post_resp.status_code == 404
    assert post_resp.json()["code"] == "entity_not_found"

    trans_resp = await client.post(
        f"/api/v1/issuers/{missing_id}/history/transition",
        json={"legal_name": "Ghost Co", "effective_date": "2020-01-01"},
    )
    assert trans_resp.status_code == 404
    assert trans_resp.json()["code"] == "entity_not_found"


async def test_issuer_summaries_pit_instrument_counts_and_total_count_headers(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    tag = uid.ticker("SUM")
    cik_a = uid.cik()
    cik_b = uid.cik()

    # Issuer A: rebranded in 2021, has 2 instruments
    resp_a = await client.post(
        "/api/v1/issuers/with-history",
        json={
            "status": "active",
            "history": {
                "legal_name": f"{tag} OldAlpha Corp",
                "cik": cik_a,
                "country": "us",
                "valid_from": "2018-01-01",
            },
        },
    )
    assert resp_a.status_code == 201
    issuer_a = resp_a.json()["issuer"]["issuer_id"]

    trans_a = await client.post(
        f"/api/v1/issuers/{issuer_a}/history/transition",
        json={
            "legal_name": f"{tag} NewAlpha Corp",
            "cik": cik_a,
            "country": "us",
            "effective_date": "2021-06-01",
            "require_active": True,
        },
    )
    assert trans_a.status_code == 200

    inst_a1 = await client.post(
        f"/api/v1/issuers/{issuer_a}/instruments",
        json={"security_type": "common_stock", "share_class": "A", "is_primary": True},
    )
    assert inst_a1.status_code == 201
    inst_a2 = await client.post(
        f"/api/v1/issuers/{issuer_a}/instruments",
        json={"security_type": "preferred_stock", "share_class": "P"},
    )
    assert inst_a2.status_code == 201

    # Issuer B: single history interval, 0 instruments
    resp_b = await client.post(
        "/api/v1/issuers/with-history",
        json={
            "status": "active",
            "history": {
                "legal_name": f"{tag} Beta Holdings",
                "cik": cik_b,
                "country": "gb",
                "valid_from": "2020-01-01",
            },
        },
    )
    assert resp_b.status_code == 201
    issuer_b = resp_b.json()["issuer"]["issuer_id"]

    # Issuer C: bare issuer with no history row and 1 instrument (status=inactive to isolate query)
    resp_c = await client.post("/api/v1/issuers", json={"status": "inactive"})
    assert resp_c.status_code == 201
    issuer_c = resp_c.json()["issuer_id"]
    inst_c1 = await client.post(
        f"/api/v1/issuers/{issuer_c}/instruments",
        json={"security_type": "common_stock", "is_primary": True},
    )
    assert inst_c1.status_code == 201

    # 1. Live summary query filtered by unique search tag returns both A and B with active history
    live_sum = await client.get("/api/v1/issuers/summaries", params={"q": tag})
    assert live_sum.status_code == 200
    assert live_sum.headers["x-total-count"] == "2"
    live_body = live_sum.json()
    assert live_body["total"] == 2
    assert live_body["limit"] == 100
    assert live_body["offset"] == 0
    by_id = {item["issuer_id"]: item for item in live_body["items"]}
    assert set(by_id) == {issuer_a, issuer_b}
    assert by_id[issuer_a]["legal_name"] == f"{tag} NewAlpha Corp"
    assert by_id[issuer_a]["cik"] == cik_a
    assert by_id[issuer_a]["country"] == "US"
    assert by_id[issuer_a]["history_valid_from"] == "2021-06-01"
    assert by_id[issuer_a]["history_valid_to"] is None
    assert by_id[issuer_a]["instrument_count"] == 2

    assert by_id[issuer_b]["legal_name"] == f"{tag} Beta Holdings"
    assert by_id[issuer_b]["country"] == "GB"
    assert by_id[issuer_b]["instrument_count"] == 0

    # 2. Historical PIT summary query (2019-06-01): only A existed with its pre-rebrand name
    pit_sum = await client.get(
        "/api/v1/issuers/summaries",
        params={"q": tag, "as_of": "2019-06-01"},
    )
    assert pit_sum.status_code == 200
    assert pit_sum.headers["x-total-count"] == "1"
    pit_body = pit_sum.json()
    assert pit_body["total"] == 1
    assert len(pit_body["items"]) == 1
    assert pit_body["items"][0]["issuer_id"] == issuer_a
    assert pit_body["items"][0]["legal_name"] == f"{tag} OldAlpha Corp"
    assert pit_body["items"][0]["history_valid_from"] == "2018-01-01"
    assert pit_body["items"][0]["history_valid_to"] == "2021-06-01"
    assert pit_body["items"][0]["instrument_count"] == 2

    # 3. Bare issuer (no history) appears when no history filter is applied, with null history fields
    bare_sum = await client.get(
        "/api/v1/issuers/summaries",
        params={"status": "inactive", "limit": 500},
    )
    assert bare_sum.status_code == 200
    bare_items = {item["issuer_id"]: item for item in bare_sum.json()["items"]}
    assert issuer_c in bare_items
    assert bare_items[issuer_c]["legal_name"] is None
    assert bare_items[issuer_c]["cik"] is None
    assert bare_items[issuer_c]["country"] is None
    assert bare_items[issuer_c]["history_valid_from"] is None
    assert bare_items[issuer_c]["history_valid_to"] is None
    assert bare_items[issuer_c]["instrument_count"] == 1

    # 4. Pagination & offset >= total preserve accurate total on both /summaries and /issuers
    page1_sum = await client.get(
        "/api/v1/issuers/summaries",
        params={"q": tag, "limit": 1, "offset": 0},
    )
    assert page1_sum.status_code == 200
    assert page1_sum.headers["x-total-count"] == "2"
    assert page1_sum.json()["total"] == 2
    assert len(page1_sum.json()["items"]) == 1

    past_end_sum = await client.get(
        "/api/v1/issuers/summaries",
        params={"q": tag, "limit": 10, "offset": 5},
    )
    assert past_end_sum.status_code == 200
    assert past_end_sum.headers["x-total-count"] == "2"
    assert past_end_sum.json() == {
        "items": [],
        "total": 2,
        "limit": 10,
        "offset": 5,
    }

    # Existing GET /api/v1/issuers preserves list[Issuer] body and emits X-Total-Count
    list_page = await client.get(
        "/api/v1/issuers",
        params={"q": tag, "limit": 1, "offset": 0},
    )
    assert list_page.status_code == 200
    assert list_page.headers["x-total-count"] == "2"
    assert isinstance(list_page.json(), list)
    assert len(list_page.json()) == 1

    list_past_end = await client.get(
        "/api/v1/issuers",
        params={"q": tag, "limit": 10, "offset": 5},
    )
    assert list_past_end.status_code == 200
    assert list_past_end.headers["x-total-count"] == "2"
    assert list_past_end.json() == []
