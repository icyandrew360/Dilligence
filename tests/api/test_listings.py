"""End-to-end API tests for /api/v1 listings, tickers, and listing_identifiers routes."""

from __future__ import annotations

from uuid import uuid4

import httpx
import pytest

from sw.api.errors import PROBLEM_MEDIA_TYPE

from .conftest import UniqueFactory

pytestmark = pytest.mark.integration


async def _create_instrument(client: httpx.AsyncClient) -> str:
    issuer_resp = await client.post("/api/v1/issuers", json={})
    assert issuer_resp.status_code == 201
    issuer_id = issuer_resp.json()["issuer_id"]

    inst_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={"security_type": "common_stock", "is_primary": True},
    )
    assert inst_resp.status_code == 201
    return inst_resp.json()["instrument_id"]


async def test_listing_with_ticker_overlap_transition_and_delist(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    inst1_id = await _create_instrument(client)
    inst2_id = await _create_instrument(client)
    exchange = uid.exchange("X")
    ticker_old = uid.ticker("OLD")
    ticker_new = uid.ticker("NEW")
    sedol = uid.sedol()

    # Atomic listing + initial ticker
    create_resp = await client.post(
        f"/api/v1/instruments/{inst1_id}/listings/with-ticker",
        json={
            "exchange": exchange.lower(),
            "currency": "usd",
            "is_primary": True,
            "listed_date": "2012-05-18",
            "ticker": ticker_old.lower(),
        },
    )
    assert create_resp.status_code == 201
    bundle = create_resp.json()
    listing_id = bundle["listing"]["listing_id"]
    assert bundle["listing"]["exchange"] == exchange
    assert bundle["ticker"]["ticker"] == ticker_old
    assert bundle["ticker"]["valid_from"] == "2012-05-18"

    # Happy path GET /instruments/{instrument_id}/listings
    list_by_inst = await client.get(f"/api/v1/instruments/{inst1_id}/listings")
    assert list_by_inst.status_code == 200
    assert [row["listing_id"] for row in list_by_inst.json()] == [listing_id]

    # Second listing on same exchange cannot hold overlapping ticker -> 409 temporal_overlap
    listing2_resp = await client.post(
        f"/api/v1/instruments/{inst2_id}/listings",
        json={
            "exchange": exchange,
            "currency": "USD",
            "listed_date": "2015-01-01",
        },
    )
    assert listing2_resp.status_code == 201
    listing2_id = listing2_resp.json()["listing_id"]

    overlap_ticker = await client.post(
        f"/api/v1/listings/{listing2_id}/tickers",
        json={"ticker": ticker_old, "valid_from": "2018-01-01"},
    )
    assert overlap_ticker.status_code == 409
    assert overlap_ticker.json()["code"] == "temporal_overlap"

    # Transition listing1 from ticker_old -> ticker_new
    trans_resp = await client.post(
        f"/api/v1/listings/{listing_id}/tickers/transition",
        json={
            "ticker": ticker_new,
            "effective_date": "2022-06-09",
            "require_active": True,
        },
    )
    assert trans_resp.status_code == 200
    assert trans_resp.json()["closed"]["valid_to"] == "2022-06-09"
    assert trans_resp.json()["opened"]["ticker"] == ticker_new

    # Happy path GET /listings/{listing_id}/tickers (all and as_of PIT)
    all_tickers = await client.get(f"/api/v1/listings/{listing_id}/tickers")
    assert all_tickers.status_code == 200
    assert [row["ticker"] for row in all_tickers.json()] == [ticker_old, ticker_new]

    pit_tickers = await client.get(
        f"/api/v1/listings/{listing_id}/tickers",
        params={"as_of": "2020-01-01"},
    )
    assert pit_tickers.status_code == 200
    assert [row["ticker"] for row in pit_tickers.json()] == [ticker_old]

    # Now listing2 CAN reuse ticker_old on same exchange starting 2022-06-09
    reuse_resp = await client.post(
        f"/api/v1/listings/{listing2_id}/tickers",
        json={"ticker": ticker_old, "valid_from": "2022-06-09"},
    )
    assert reuse_resp.status_code == 201

    # Add listing identifier SEDOL and delist listing1 -> closes open ticker & SEDOL atomically
    sedol_resp = await client.post(
        f"/api/v1/listings/{listing_id}/identifiers",
        json={
            "identifier_type": "sedol",
            "identifier_value": sedol,
            "valid_from": "2012-05-18",
        },
    )
    assert sedol_resp.status_code == 201

    delist_resp = await client.post(
        f"/api/v1/listings/{listing_id}/delist",
        json={
            "delisted_date": "2025-01-15",
            "reason": "voluntary",
        },
    )
    assert delist_resp.status_code == 200
    delisted = delist_resp.json()
    assert delisted["status"] == "delisted"
    assert delisted["is_primary"] is False
    assert delisted["delisted_date"] == "2025-01-15"
    assert delisted["delisting_reason"] == "voluntary"

    # Active ticker is now closed (404) and lowercase identifier_type query works
    assert (await client.get(f"/api/v1/listings/{listing_id}/tickers/active")).status_code == 404
    idents_resp = await client.get(
        f"/api/v1/listings/{listing_id}/identifiers",
        params={"identifier_type": "sedol"},
    )
    assert idents_resp.status_code == 200
    assert idents_resp.json()[0]["valid_to"] == "2025-01-15"


async def test_listing_patch_replace_primary_close_endpoints_and_404_consistency(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    inst_id = await _create_instrument(client)
    ex1 = uid.exchange("A")
    ex2 = uid.exchange("B")
    ex3 = uid.exchange("C")
    ticker_c = uid.ticker("C")
    ric1 = uid.ric("N")
    ric2 = uid.ric("Q")
    sedol_close = uid.sedol()

    l1_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/listings",
        json={"exchange": ex1, "currency": "USD", "is_primary": True},
    )
    assert l1_resp.status_code == 201
    l1 = l1_resp.json()

    # replace_primary=True atomically promotes l2 and demotes l1
    l2_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/listings",
        json={
            "exchange": ex2,
            "currency": "CAD",
            "is_primary": True,
            "replace_primary": True,
        },
    )
    assert l2_resp.status_code == 201
    l2 = l2_resp.json()
    assert l2["is_primary"] is True

    l1_check = await client.get(f"/api/v1/listings/{l1['listing_id']}")
    assert l1_check.status_code == 200
    assert l1_check.json()["is_primary"] is False

    # set-primary promotes l1 back
    promoted = await client.post(
        f"/api/v1/instruments/{inst_id}/listings/{l1['listing_id']}/set-primary"
    )
    assert promoted.status_code == 200
    assert promoted.json()["is_primary"] is True

    # PATCH /api/v1/listings/{listing_id}: happy path, empty {} no-op, and explicit null -> 422
    noop_patch = await client.patch(f"/api/v1/listings/{l2['listing_id']}", json={})
    assert noop_patch.status_code == 200
    assert noop_patch.json()["currency"] == "CAD"

    null_patch = await client.patch(
        f"/api/v1/listings/{l2['listing_id']}",
        json={"currency": None},
    )
    assert null_patch.status_code == 422
    assert null_patch.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)

    patch_resp = await client.patch(
        f"/api/v1/listings/{l2['listing_id']}",
        json={"currency": "eur", "status": "suspended"},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["currency"] == "EUR"
    assert patch_resp.json()["status"] == "suspended"

    # Close active ticker via POST /listings/{listing_id}/tickers/close
    add_tick = await client.post(
        f"/api/v1/listings/{l2['listing_id']}/tickers",
        json={"ticker": ticker_c, "valid_from": "2020-01-01"},
    )
    assert add_tick.status_code == 201

    close_tick = await client.post(
        f"/api/v1/listings/{l2['listing_id']}/tickers/close",
        json={"valid_to": "2023-06-01"},
    )
    assert close_tick.status_code == 200
    assert close_tick.json()["valid_to"] == "2023-06-01"

    # require_active=True on ticker transition fails when no active ticker exists
    req_active_tick = await client.post(
        f"/api/v1/listings/{l2['listing_id']}/tickers/transition",
        json={
            "ticker": uid.ticker("D"),
            "effective_date": "2024-01-01",
            "require_active": True,
        },
    )
    assert req_active_tick.status_code == 409
    assert req_active_tick.json()["code"] == "temporal_validation_error"

    # Listing identifier add, transition, close by PK, and close active by type
    li_resp = await client.post(
        f"/api/v1/listings/{l1['listing_id']}/identifiers",
        json={
            "identifier_type": "RIC",
            "identifier_value": ric1,
            "valid_from": "2015-05-21",
        },
    )
    assert li_resp.status_code == 201
    assert li_resp.json()["identifier_value"] == ric1

    trans = await client.post(
        f"/api/v1/listings/{l1['listing_id']}/identifiers/transition",
        json={
            "identifier_type": "RIC",
            "identifier_value": ric2,
            "effective_date": "2024-01-01",
            "require_active": True,
        },
    )
    assert trans.status_code == 200
    opened_id = trans.json()["opened"]["listing_identifier_id"]

    closed_pk = await client.post(
        f"/api/v1/listing-identifiers/{opened_id}/close",
        json={"valid_to": "2025-01-01"},
    )
    assert closed_pk.status_code == 200
    assert closed_pk.json()["valid_to"] == "2025-01-01"

    # Close active listing identifier via POST /listings/{listing_id}/identifiers/close
    sedol_add = await client.post(
        f"/api/v1/listings/{l1['listing_id']}/identifiers",
        json={
            "identifier_type": "SEDOL",
            "identifier_value": sedol_close,
            "valid_from": "2015-05-21",
        },
    )
    assert sedol_add.status_code == 201

    closed_active = await client.post(
        f"/api/v1/listings/{l1['listing_id']}/identifiers/close",
        json={"identifier_type": "sedol", "valid_to": "2024-12-31"},
    )
    assert closed_active.status_code == 200
    assert closed_active.json()["valid_to"] == "2024-12-31"

    # Missing path-referenced parents consistently return 404 across GET & POST sibling routes
    missing_inst = uuid4()
    missing_listing = uuid4()
    for resp in (
        await client.get(f"/api/v1/instruments/{missing_inst}/listings"),
        await client.post(
            f"/api/v1/instruments/{missing_inst}/listings",
            json={"exchange": ex3, "currency": "USD"},
        ),
        await client.post(
            f"/api/v1/instruments/{missing_inst}/listings/with-ticker",
            json={
                "exchange": ex3,
                "currency": "USD",
                "listed_date": "2020-01-01",
                "ticker": uid.ticker("M"),
            },
        ),
        await client.get(f"/api/v1/listings/{missing_listing}/tickers"),
        await client.post(
            f"/api/v1/listings/{missing_listing}/tickers",
            json={"ticker": uid.ticker("N"), "valid_from": "2020-01-01"},
        ),
        await client.post(
            f"/api/v1/listings/{missing_listing}/identifiers",
            json={
                "identifier_type": "SEDOL",
                "identifier_value": uid.sedol(),
                "valid_from": "2020-01-01",
            },
        ),
    ):
        assert resp.status_code == 404
        assert resp.json()["code"] == "entity_not_found"
