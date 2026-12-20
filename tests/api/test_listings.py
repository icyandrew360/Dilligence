"""End-to-end API tests for /api/v1 listings, tickers, and listing_identifiers routes."""

from __future__ import annotations

from uuid import uuid4

import httpx


async def _create_instrument(client: httpx.AsyncClient) -> str:
    issuer_id = (await client.post("/api/v1/issuers", json={})).json()["issuer_id"]
    return (
        await client.post(
            f"/api/v1/issuers/{issuer_id}/instruments",
            json={"security_type": "common_stock", "is_primary": True},
        )
    ).json()["instrument_id"]


async def test_listing_with_ticker_overlap_transition_and_delist(
    client: httpx.AsyncClient,
) -> None:
    inst1_id = await _create_instrument(client)
    inst2_id = await _create_instrument(client)

    # Atomic listing + initial ticker
    create_resp = await client.post(
        f"/api/v1/instruments/{inst1_id}/listings/with-ticker",
        json={
            "exchange": "xnas",
            "currency": "usd",
            "is_primary": True,
            "listed_date": "2012-05-18",
            "ticker": "fb",
        },
    )
    assert create_resp.status_code == 201
    bundle = create_resp.json()
    listing_id = bundle["listing"]["listing_id"]
    assert bundle["listing"]["exchange"] == "XNAS"
    assert bundle["ticker"]["ticker"] == "FB"
    assert bundle["ticker"]["valid_from"] == "2012-05-18"

    # Second listing on same exchange cannot hold overlapping ticker FB -> 409 temporal_overlap
    listing2_id = (
        await client.post(
            f"/api/v1/instruments/{inst2_id}/listings",
            json={
                "exchange": "XNAS",
                "currency": "USD",
                "listed_date": "2015-01-01",
            },
        )
    ).json()["listing_id"]
    overlap_ticker = await client.post(
        f"/api/v1/listings/{listing2_id}/tickers",
        json={"ticker": "FB", "valid_from": "2018-01-01"},
    )
    assert overlap_ticker.status_code == 409
    assert overlap_ticker.json()["code"] == "temporal_overlap"

    # Transition listing1 from FB -> META
    trans_resp = await client.post(
        f"/api/v1/listings/{listing_id}/tickers/transition",
        json={"ticker": "META", "effective_date": "2022-06-09"},
    )
    assert trans_resp.status_code == 200
    assert trans_resp.json()["closed"]["valid_to"] == "2022-06-09"
    assert trans_resp.json()["opened"]["ticker"] == "META"

    # Now listing2 CAN reuse FB on XNAS starting 2022-06-09 (half-open [valid_from, valid_to))
    reuse_resp = await client.post(
        f"/api/v1/listings/{listing2_id}/tickers",
        json={"ticker": "FB", "valid_from": "2022-06-09"},
    )
    assert reuse_resp.status_code == 201

    # Add listing identifier SEDOL and delist listing1 -> closes open ticker & SEDOL atomically
    sedol_resp = await client.post(
        f"/api/v1/listings/{listing_id}/identifiers",
        json={
            "identifier_type": "SEDOL",
            "identifier_value": "B7TL820",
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

    # Active ticker is now closed (404 on /tickers/active) and listing identifier has valid_to set
    assert (await client.get(f"/api/v1/listings/{listing_id}/tickers/active")).status_code == 404
    idents = (await client.get(f"/api/v1/listings/{listing_id}/identifiers")).json()
    assert idents[0]["valid_to"] == "2025-01-15"


async def test_listing_primary_promotion_and_identifier_transitions(
    client: httpx.AsyncClient,
) -> None:
    inst_id = await _create_instrument(client)

    l1 = (
        await client.post(
            f"/api/v1/instruments/{inst_id}/listings",
            json={"exchange": "XNYS", "currency": "USD", "is_primary": True},
        )
    ).json()
    l2 = (
        await client.post(
            f"/api/v1/instruments/{inst_id}/listings",
            json={"exchange": "XTSE", "currency": "CAD", "is_primary": False},
        )
    ).json()

    promoted = await client.post(
        f"/api/v1/instruments/{inst_id}/listings/{l2['listing_id']}/set-primary"
    )
    assert promoted.status_code == 200
    assert promoted.json()["is_primary"] is True
    assert (await client.get(f"/api/v1/listings/{l1['listing_id']}")).json()["is_primary"] is False

    # Listing identifier add, transition, and close by PK
    li = (
        await client.post(
            f"/api/v1/listings/{l1['listing_id']}/identifiers",
            json={
                "identifier_type": "RIC",
                "identifier_value": "SHOP.N",
                "valid_from": "2015-05-21",
            },
        )
    ).json()
    assert li["identifier_value"] == "SHOP.N"

    trans = await client.post(
        f"/api/v1/listings/{l1['listing_id']}/identifiers/transition",
        json={
            "identifier_type": "RIC",
            "identifier_value": "SHOP.OQ",
            "effective_date": "2024-01-01",
        },
    )
    assert trans.status_code == 200
    opened_id = trans.json()["opened"]["listing_identifier_id"]

    closed = await client.post(
        f"/api/v1/listing-identifiers/{opened_id}/close",
        json={"valid_to": "2025-01-01"},
    )
    assert closed.status_code == 200
    assert closed.json()["valid_to"] == "2025-01-01"

    # Missing parent returns 404
    assert (await client.get(f"/api/v1/instruments/{uuid4()}/listings")).status_code == 404
    assert (await client.get(f"/api/v1/listings/{uuid4()}/tickers")).status_code == 404
