"""End-to-end API tests for /api/v1/resolve single and batch PIT resolution routes."""

from __future__ import annotations

import httpx

from sw.api.errors import PROBLEM_MEDIA_TYPE


async def _seed_cross_listed_security(client: httpx.AsyncClient) -> dict[str, str]:
    bundle = (
        await client.post(
            "/api/v1/issuers/with-history",
            json={
                "history": {
                    "legal_name": "Shopify Inc.",
                    "cik": "0001594805",
                    "country": "CA",
                    "valid_from": "2015-01-01",
                }
            },
        )
    ).json()
    issuer_id = bundle["issuer"]["issuer_id"]

    inst = (
        await client.post(
            f"/api/v1/issuers/{issuer_id}/instruments",
            json={
                "security_type": "common_stock",
                "share_class": "Class A",
                "share_class_figi": "BBG008N1BZH1",
                "is_primary": True,
            },
        )
    ).json()
    instrument_id = inst["instrument_id"]

    await client.post(
        f"/api/v1/instruments/{instrument_id}/identifiers",
        json={
            "identifier_type": "ISIN",
            "identifier_value": "CA82509L1076",
            "valid_from": "2015-05-21",
        },
    )

    us_listing = (
        await client.post(
            f"/api/v1/instruments/{instrument_id}/listings/with-ticker",
            json={
                "exchange": "XNYS",
                "currency": "USD",
                "is_primary": True,
                "listed_date": "2015-05-21",
                "ticker": "SHOP",
            },
        )
    ).json()["listing"]

    ca_listing = (
        await client.post(
            f"/api/v1/instruments/{instrument_id}/listings/with-ticker",
            json={
                "exchange": "XTSE",
                "currency": "CAD",
                "is_primary": False,
                "listed_date": "2015-05-21",
                "ticker": "SHOP",
            },
        )
    ).json()["listing"]

    await client.post(
        f"/api/v1/listings/{us_listing['listing_id']}/identifiers",
        json={
            "identifier_type": "SEDOL",
            "identifier_value": "BXDZ9Z0",
            "valid_from": "2015-05-21",
        },
    )

    return {
        "issuer_id": issuer_id,
        "instrument_id": instrument_id,
        "us_listing_id": us_listing["listing_id"],
        "ca_listing_id": ca_listing["listing_id"],
    }


async def test_resolve_ticker_single_ambiguity_matches_and_batch(
    client: httpx.AsyncClient,
) -> None:
    ids = await _seed_cross_listed_security(client)

    # Ambiguous without exchange -> 409 with candidate matches
    amb = await client.get(
        "/api/v1/resolve/ticker",
        params={"ticker": "SHOP", "as_of": "2020-06-01"},
    )
    assert amb.status_code == 409
    assert amb.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    amb_body = amb.json()
    assert amb_body["code"] == "ambiguous_resolution"
    assert len(amb_body["matches"]) == 2
    assert {m["exchange"] for m in amb_body["matches"]} == {"XNYS", "XTSE"}

    # Disambiguated with exchange -> 200
    ok = await client.get(
        "/api/v1/resolve/ticker",
        params={"ticker": "shop", "exchange": "xnys", "as_of": "2020-06-01"},
    )
    assert ok.status_code == 200
    assert ok.json()["listing_id"] == ids["us_listing_id"]
    assert ok.json()["legal_name"] == "Shopify Inc."

    # Before listed date -> 404
    miss = await client.get(
        "/api/v1/resolve/ticker",
        params={"ticker": "SHOP", "exchange": "XNYS", "as_of": "2014-01-01"},
    )
    assert miss.status_code == 404
    assert miss.json()["code"] == "entity_not_found"

    # Multi-match endpoint returns 200 list
    matches = await client.get(
        "/api/v1/resolve/ticker/matches",
        params={"ticker": "SHOP", "as_of": "2020-06-01"},
    )
    assert matches.status_code == 200
    assert len(matches.json()) == 2

    # Batch ticker resolution preserves order and returns None for misses
    batch = await client.post(
        "/api/v1/resolve/tickers/batch",
        json={
            "keys": [
                {"ticker": "SHOP", "exchange": "XTSE", "as_of_date": "2020-06-01"},
                {"ticker": "ZZZZ", "exchange": "XNYS", "as_of_date": "2020-06-01"},
                {"ticker": "SHOP", "exchange": "XNYS", "as_of_date": "2020-06-01"},
            ]
        },
    )
    assert batch.status_code == 200
    results = batch.json()["results"]
    assert len(results) == 3
    assert results[0]["listing_id"] == ids["ca_listing_id"]
    assert results[1] is None
    assert results[2]["listing_id"] == ids["us_listing_id"]


async def test_resolve_identifier_batch_and_cik(client: httpx.AsyncClient) -> None:
    ids = await _seed_cross_listed_security(client)

    # Security identifier (ISIN) with canonical listing resolution & preferred exchange
    isin_resp = await client.get(
        "/api/v1/resolve/identifier",
        params={
            "identifier_type": "ISIN",
            "identifier_value": "CA82509L1076",
            "as_of": "2020-06-01",
            "resolve_canonical_listing": "true",
            "preferred_exchanges": ["XTSE", "XNYS"],
        },
    )
    assert isin_resp.status_code == 200
    assert isin_resp.json()["instrument_id"] == ids["instrument_id"]
    assert isin_resp.json()["listing_id"] == ids["ca_listing_id"]

    # Listing identifier (SEDOL)
    sedol_resp = await client.get(
        "/api/v1/resolve/identifier",
        params={
            "identifier_type": "SEDOL",
            "identifier_value": "BXDZ9Z0",
            "as_of": "2020-06-01",
        },
    )
    assert sedol_resp.status_code == 200
    assert sedol_resp.json()["listing_id"] == ids["us_listing_id"]

    # Batch mixed-scheme resolution (ISIN + SEDOL + SHARE_CLASS_FIGI + miss)
    batch_resp = await client.post(
        "/api/v1/resolve/identifiers/batch",
        json={
            "resolve_canonical_listing": True,
            "preferred_exchanges": ["XNYS"],
            "keys": [
                {
                    "identifier_type": "ISIN",
                    "identifier_value": "CA82509L1076",
                    "as_of_date": "2020-06-01",
                },
                {
                    "identifier_type": "SEDOL",
                    "identifier_value": "BXDZ9Z0",
                    "as_of_date": "2020-06-01",
                },
                {
                    "identifier_type": "SHARE_CLASS_FIGI",
                    "identifier_value": "BBG008N1BZH1",
                    "as_of_date": "2020-06-01",
                },
                {
                    "identifier_type": "CUSIP",
                    "identifier_value": "000000000",
                    "as_of_date": "2020-06-01",
                },
            ],
        },
    )
    assert batch_resp.status_code == 200
    results = batch_resp.json()["results"]
    assert [r["instrument_id"] if r else None for r in results] == [
        ids["instrument_id"],
        ids["instrument_id"],
        ids["instrument_id"],
        None,
    ]
    assert results[0]["listing_id"] == ids["us_listing_id"]

    # CIK resolution with include_instruments=True
    cik_resp = await client.get(
        "/api/v1/resolve/issuer/cik/0001594805",
        params={"as_of": "2020-06-01", "include_instruments": "true"},
    )
    assert cik_resp.status_code == 200
    cik_body = cik_resp.json()
    assert cik_body["issuer_id"] == ids["issuer_id"]
    assert len(cik_body["instruments"]) == 1
    assert cik_body["instruments"][0]["instrument_id"] == ids["instrument_id"]

    # Unknown CIK -> 404
    miss_cik = await client.get(
        "/api/v1/resolve/issuer/cik/9999999999",
        params={"as_of": "2020-06-01"},
    )
    assert miss_cik.status_code == 404
