"""End-to-end API tests for /api/v1/resolve single and batch PIT resolution routes."""

from __future__ import annotations

import httpx
import pytest

from sw.api.errors import PROBLEM_MEDIA_TYPE
from sw.api.schemas.security_master.resolution import MAX_RESOLUTION_BATCH_SIZE

from .conftest import UniqueFactory

pytestmark = pytest.mark.integration


async def _seed_cross_listed_security(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> dict[str, str]:
    cik = uid.cik()
    figi = uid.figi("S")
    isin = uid.isin("CA")
    sedol = uid.sedol()
    ticker = uid.ticker("X")
    ex_us = uid.exchange("U")
    ex_ca = uid.exchange("C")

    bundle_resp = await client.post(
        "/api/v1/issuers/with-history",
        json={
            "history": {
                "legal_name": f"CrossList Corp {cik}",
                "cik": cik,
                "country": "CA",
                "valid_from": "2015-01-01",
            }
        },
    )
    assert bundle_resp.status_code == 201
    issuer_id = bundle_resp.json()["issuer"]["issuer_id"]

    inst_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={
            "security_type": "common_stock",
            "share_class": "Class A",
            "share_class_figi": figi,
            "is_primary": True,
        },
    )
    assert inst_resp.status_code == 201
    instrument_id = inst_resp.json()["instrument_id"]

    isin_resp = await client.post(
        f"/api/v1/instruments/{instrument_id}/identifiers",
        json={
            "identifier_type": "ISIN",
            "identifier_value": isin,
            "valid_from": "2015-05-21",
        },
    )
    assert isin_resp.status_code == 201

    us_resp = await client.post(
        f"/api/v1/instruments/{instrument_id}/listings/with-ticker",
        json={
            "exchange": ex_us,
            "currency": "USD",
            "is_primary": True,
            "listed_date": "2015-05-21",
            "ticker": ticker,
        },
    )
    assert us_resp.status_code == 201
    us_listing_id = us_resp.json()["listing"]["listing_id"]

    ca_resp = await client.post(
        f"/api/v1/instruments/{instrument_id}/listings/with-ticker",
        json={
            "exchange": ex_ca,
            "currency": "CAD",
            "is_primary": False,
            "listed_date": "2015-05-21",
            "ticker": ticker,
        },
    )
    assert ca_resp.status_code == 201
    ca_listing_id = ca_resp.json()["listing"]["listing_id"]

    sedol_resp = await client.post(
        f"/api/v1/listings/{us_listing_id}/identifiers",
        json={
            "identifier_type": "SEDOL",
            "identifier_value": sedol,
            "valid_from": "2015-05-21",
        },
    )
    assert sedol_resp.status_code == 201

    return {
        "issuer_id": issuer_id,
        "instrument_id": instrument_id,
        "us_listing_id": us_listing_id,
        "ca_listing_id": ca_listing_id,
        "cik": cik,
        "figi": figi,
        "isin": isin,
        "sedol": sedol,
        "ticker": ticker,
        "ex_us": ex_us,
        "ex_ca": ex_ca,
        "legal_name": f"CrossList Corp {cik}",
    }


async def test_resolve_ticker_single_ambiguity_matches_and_batch(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    s = await _seed_cross_listed_security(client, uid)

    # Ambiguous without exchange -> 409 with candidate matches
    amb = await client.get(
        "/api/v1/resolve/ticker",
        params={"ticker": s["ticker"], "as_of": "2020-06-01"},
    )
    assert amb.status_code == 409
    assert amb.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    amb_body = amb.json()
    assert amb_body["code"] == "ambiguous_resolution"
    assert len(amb_body["matches"]) == 2
    assert {m["exchange"] for m in amb_body["matches"]} == {s["ex_us"], s["ex_ca"]}

    # Disambiguated with lowercase exchange -> 200
    ok = await client.get(
        "/api/v1/resolve/ticker",
        params={
            "ticker": s["ticker"].lower(),
            "exchange": s["ex_us"].lower(),
            "as_of": "2020-06-01",
        },
    )
    assert ok.status_code == 200
    assert ok.json()["listing_id"] == s["us_listing_id"]
    assert ok.json()["legal_name"] == s["legal_name"]

    # Before listed date -> 404
    miss = await client.get(
        "/api/v1/resolve/ticker",
        params={"ticker": s["ticker"], "exchange": s["ex_us"], "as_of": "2014-01-01"},
    )
    assert miss.status_code == 404
    assert miss.json()["code"] == "entity_not_found"

    # Multi-match endpoint returns 200 list
    matches = await client.get(
        "/api/v1/resolve/ticker/matches",
        params={"ticker": s["ticker"], "as_of": "2020-06-01"},
    )
    assert matches.status_code == 200
    assert len(matches.json()) == 2

    # Batch ticker resolution preserves order and returns None for misses
    batch = await client.post(
        "/api/v1/resolve/tickers/batch",
        json={
            "keys": [
                {"ticker": s["ticker"], "exchange": s["ex_ca"], "as_of_date": "2020-06-01"},
                {"ticker": uid.ticker("MISS"), "exchange": s["ex_us"], "as_of_date": "2020-06-01"},
                {"ticker": s["ticker"], "exchange": s["ex_us"], "as_of_date": "2020-06-01"},
            ]
        },
    )
    assert batch.status_code == 200
    results = batch.json()["results"]
    assert len(results) == 3
    assert results[0]["listing_id"] == s["ca_listing_id"]
    assert results[1] is None
    assert results[2]["listing_id"] == s["us_listing_id"]

    # Batch ambiguity reports structured item_index and matches
    batch_amb = await client.post(
        "/api/v1/resolve/tickers/batch",
        json={
            "keys": [
                {"ticker": s["ticker"], "exchange": s["ex_us"], "as_of_date": "2020-06-01"},
                {"ticker": s["ticker"], "as_of_date": "2020-06-01"},
            ]
        },
    )
    assert batch_amb.status_code == 409
    assert batch_amb.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    amb_payload = batch_amb.json()
    assert amb_payload["code"] == "ambiguous_resolution"
    assert amb_payload["item_index"] == 1
    assert len(amb_payload["matches"]) == 2


async def test_resolve_identifier_case_insensitivity_batch_and_cik(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    s = await _seed_cross_listed_security(client, uid)

    # Lowercase identifier_type accepted on GET /resolve/identifier
    isin_resp = await client.get(
        "/api/v1/resolve/identifier",
        params={
            "identifier_type": "isin",
            "identifier_value": s["isin"].lower(),
            "as_of": "2020-06-01",
            "resolve_canonical_listing": "true",
            "preferred_exchanges": [s["ex_ca"], s["ex_us"]],
        },
    )
    assert isin_resp.status_code == 200
    assert isin_resp.json()["instrument_id"] == s["instrument_id"]
    assert isin_resp.json()["listing_id"] == s["ca_listing_id"]

    # Listing identifier (SEDOL) with lowercase identifier_type
    sedol_resp = await client.get(
        "/api/v1/resolve/identifier",
        params={
            "identifier_type": "sedol",
            "identifier_value": s["sedol"],
            "as_of": "2020-06-01",
        },
    )
    assert sedol_resp.status_code == 200
    assert sedol_resp.json()["listing_id"] == s["us_listing_id"]

    # Batch mixed-scheme resolution (ISIN + SEDOL + SHARE_CLASS_FIGI + miss)
    batch_resp = await client.post(
        "/api/v1/resolve/identifiers/batch",
        json={
            "resolve_canonical_listing": True,
            "preferred_exchanges": [s["ex_us"]],
            "keys": [
                {
                    "identifier_type": "isin",
                    "identifier_value": s["isin"],
                    "as_of_date": "2020-06-01",
                },
                {
                    "identifier_type": "SEDOL",
                    "identifier_value": s["sedol"],
                    "as_of_date": "2020-06-01",
                },
                {
                    "identifier_type": "SHARE_CLASS_FIGI",
                    "identifier_value": s["figi"],
                    "as_of_date": "2020-06-01",
                },
                {
                    "identifier_type": "CUSIP",
                    "identifier_value": uid.cusip(),
                    "as_of_date": "2020-06-01",
                },
            ],
        },
    )
    assert batch_resp.status_code == 200
    results = batch_resp.json()["results"]
    assert [r["instrument_id"] if r else None for r in results] == [
        s["instrument_id"],
        s["instrument_id"],
        s["instrument_id"],
        None,
    ]
    assert results[0]["listing_id"] == s["us_listing_id"]

    # CIK resolution with include_instruments=True
    cik_resp = await client.get(
        f"/api/v1/resolve/issuer/cik/{s['cik']}",
        params={"as_of": "2020-06-01", "include_instruments": "true"},
    )
    assert cik_resp.status_code == 200
    cik_body = cik_resp.json()
    assert cik_body["issuer_id"] == s["issuer_id"]
    assert len(cik_body["instruments"]) == 1
    assert cik_body["instruments"][0]["instrument_id"] == s["instrument_id"]

    # Unknown CIK -> 404
    miss_cik = await client.get(
        f"/api/v1/resolve/issuer/cik/{uid.cik()}",
        params={"as_of": "2020-06-01"},
    )
    assert miss_cik.status_code == 404


async def test_resolve_validation_boundaries_and_batch_size_cap(
    client: httpx.AsyncClient,
) -> None:
    # Whitespace query/path params rejected at FastAPI boundary -> 422 ProblemDetail
    for url, params in (
        ("/api/v1/resolve/ticker", {"ticker": "   "}),
        ("/api/v1/resolve/ticker", {"ticker": "ABC", "exchange": "   "}),
        (
            "/api/v1/resolve/identifier",
            {"identifier_type": "ISIN", "identifier_value": "   "},
        ),
        ("/api/v1/resolve/issuer/cik/%20", {}),
    ):
        resp = await client.get(url, params=params)
        assert resp.status_code == 422
        assert resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        assert resp.json()["code"] == "validation_error"

    # Batch size > MAX_RESOLUTION_BATCH_SIZE (1000) -> 422 ProblemDetail
    too_many_tickers = [
        {"ticker": "A", "as_of_date": "2020-01-01"}
        for _ in range(MAX_RESOLUTION_BATCH_SIZE + 1)
    ]
    ticker_cap_resp = await client.post(
        "/api/v1/resolve/tickers/batch",
        json={"keys": too_many_tickers},
    )
    assert ticker_cap_resp.status_code == 422
    assert ticker_cap_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert ticker_cap_resp.json()["code"] == "validation_error"

    too_many_idents = [
        {
            "identifier_type": "ISIN",
            "identifier_value": "XX0000000001",
            "as_of_date": "2020-01-01",
        }
        for _ in range(MAX_RESOLUTION_BATCH_SIZE + 1)
    ]
    ident_cap_resp = await client.post(
        "/api/v1/resolve/identifiers/batch",
        json={"keys": too_many_idents},
    )
    assert ident_cap_resp.status_code == 422
    assert ident_cap_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert ident_cap_resp.json()["code"] == "validation_error"
