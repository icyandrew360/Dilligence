"""End-to-end API tests for /api/v1/universe survivorship-bias-free routes."""

from __future__ import annotations

import httpx
import pytest

from sw.api.errors import PROBLEM_MEDIA_TYPE

from .conftest import UniqueFactory

pytestmark = pytest.mark.integration


async def _create_issuer_with_history(
    client: httpx.AsyncClient,
    legal_name: str,
    country: str,
    valid_from: str,
) -> str:
    resp = await client.post(
        "/api/v1/issuers/with-history",
        json={
            "history": {
                "legal_name": legal_name,
                "country": country,
                "valid_from": valid_from,
            }
        },
    )
    assert resp.status_code == 201
    return resp.json()["issuer"]["issuer_id"]


async def _create_instrument(
    client: httpx.AsyncClient,
    issuer_id: str,
    *,
    security_type: str = "common_stock",
    is_primary: bool = True,
) -> str:
    resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={"security_type": security_type, "is_primary": is_primary},
    )
    assert resp.status_code == 201
    return resp.json()["instrument_id"]


async def _seed_universe(client: httpx.AsyncClient, uid: UniqueFactory) -> dict[str, str]:
    ex_us = uid.exchange("U")
    ex_alt = uid.exchange("A")

    # 1. Survivor (common_stock, dual-listed on ex_us + ex_alt, USD + CAD)
    iss1 = await _create_issuer_with_history(client, "Survivor Inc.", "US", "2018-01-01")
    i1 = await _create_instrument(client, iss1, security_type="common_stock")
    l1_us_resp = await client.post(
        f"/api/v1/instruments/{i1}/listings/with-ticker",
        json={
            "exchange": ex_us,
            "currency": "USD",
            "is_primary": True,
            "listed_date": "2018-01-01",
            "ticker": uid.ticker("S"),
        },
    )
    assert l1_us_resp.status_code == 201
    l1_us = l1_us_resp.json()["listing"]["listing_id"]

    l1_alt_resp = await client.post(
        f"/api/v1/instruments/{i1}/listings/with-ticker",
        json={
            "exchange": ex_alt,
            "currency": "CAD",
            "is_primary": False,
            "listed_date": "2018-06-01",
            "ticker": uid.ticker("SA"),
        },
    )
    assert l1_alt_resp.status_code == 201
    l1_alt = l1_alt_resp.json()["listing"]["listing_id"]

    # 2. Delisted company: listed 2018-01-01, delisted 2021-07-01 via merger
    iss2 = await _create_issuer_with_history(client, "Acquired Corp.", "US", "2018-01-01")
    i2 = await _create_instrument(client, iss2, security_type="common_stock")
    l2_resp = await client.post(
        f"/api/v1/instruments/{i2}/listings/with-ticker",
        json={
            "exchange": ex_us,
            "currency": "USD",
            "is_primary": True,
            "listed_date": "2018-01-01",
            "ticker": uid.ticker("A"),
        },
    )
    assert l2_resp.status_code == 201
    l2 = l2_resp.json()["listing"]["listing_id"]

    delist_resp = await client.post(
        f"/api/v1/listings/{l2}/delist",
        json={"delisted_date": "2021-07-01", "reason": "merger"},
    )
    assert delist_resp.status_code == 200

    # 3. New entrant ETF listed 2022-01-15 (no ticker attached -> tests require_active_ticker)
    iss3 = await _create_issuer_with_history(client, "New Entrant ETF", "CA", "2022-01-01")
    i3 = await _create_instrument(client, iss3, security_type="etf")
    l3_resp = await client.post(
        f"/api/v1/instruments/{i3}/listings",
        json={
            "exchange": ex_us,
            "currency": "USD",
            "is_primary": True,
            "listed_date": "2022-01-15",
        },
    )
    assert l3_resp.status_code == 201
    l3 = l3_resp.json()["listing_id"]

    return {
        "ex_us": ex_us,
        "ex_alt": ex_alt,
        "surv_inst": i1,
        "surv": l1_us,
        "surv_alt": l1_alt,
        "acqd": l2,
        "newc": l3,
    }


async def test_universe_snapshot_range_diff_and_grain_filters(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    s = await _seed_universe(client, uid)

    # Snapshot on 2020-06-01 includes both SURV and later-delisted ACQD (no survivorship bias!)
    snap_2020 = await client.get(
        "/api/v1/universe",
        params={"as_of": "2020-06-01", "exchanges": [s["ex_us"]]},
    )
    assert snap_2020.status_code == 200
    snap_ids = {m["listing_id"] for m in snap_2020.json()["members"]}
    assert snap_ids == {s["surv"], s["acqd"]}

    # Country, security_types, currencies, and require_active_ticker filters
    etf_only = await client.get(
        "/api/v1/universe",
        params={
            "as_of": "2023-01-01",
            "exchanges": [s["ex_us"]],
            "countries": ["CA"],
            "security_types": ["etf"],
            "currencies": ["USD"],
        },
    )
    assert etf_only.status_code == 200
    assert [m["listing_id"] for m in etf_only.json()["members"]] == [s["newc"]]

    # require_active_ticker=true excludes ticker-less ETF listing
    with_ticker_only = await client.get(
        "/api/v1/universe",
        params={
            "as_of": "2023-01-01",
            "exchanges": [s["ex_us"]],
            "require_active_ticker": "true",
        },
    )
    assert with_ticker_only.status_code == 200
    assert [m["listing_id"] for m in with_ticker_only.json()["members"]] == [s["surv"]]

    # grain=instrument with preferred_exchanges deduplicates dual-listed survivor deterministically
    inst_grain = await client.get(
        "/api/v1/universe",
        params={
            "as_of": "2023-01-01",
            "exchanges": [s["ex_us"], s["ex_alt"]],
            "grain": "instrument",
            "preferred_exchanges": [s["ex_alt"], s["ex_us"]],
            "security_types": ["common_stock"],
        },
    )
    assert inst_grain.status_code == 200
    members = inst_grain.json()["members"]
    assert len(members) == 1
    assert members[0]["instrument_id"] == s["surv_inst"]
    assert members[0]["listing_id"] == s["surv_alt"]

    # Currencies filter selects only CAD listing
    cad_only = await client.get(
        "/api/v1/universe",
        params={
            "as_of": "2023-01-01",
            "exchanges": [s["ex_us"], s["ex_alt"]],
            "currencies": ["cad"],
        },
    )
    assert cad_only.status_code == 200
    assert [m["listing_id"] for m in cad_only.json()["members"]] == [s["surv_alt"]]

    # Range query masks future delisting metadata beyond end_date (no look-ahead bias)
    rng = await client.get(
        "/api/v1/universe/range",
        params={
            "start_date": "2020-01-01",
            "end_date": "2020-12-31",
            "exchanges": [s["ex_us"]],
        },
    )
    assert rng.status_code == 200
    by_id = {m["listing_id"]: m for m in rng.json()}
    assert by_id[s["acqd"]]["delisted_date"] is None
    assert by_id[s["acqd"]]["delisting_reason"] is None

    # Diff between 2020-06-01 and 2023-01-01 captures NEWC addition and ACQD merger exit
    diff = await client.get(
        "/api/v1/universe/diff",
        params={
            "from_date": "2020-06-01",
            "to_date": "2023-01-01",
            "exchanges": [s["ex_us"]],
        },
    )
    assert diff.status_code == 200
    diff_body = diff.json()
    added_ids = {m["listing_id"] for m in diff_body["added"]}
    removed_map = {r["member"]["listing_id"]: r for r in diff_body["removed"]}
    assert s["newc"] in added_ids
    assert s["acqd"] in removed_map
    assert removed_map[s["acqd"]]["delisted_date"] == "2021-07-01"
    assert removed_map[s["acqd"]]["delisting_reason"] == "merger"

    # Invalid date range and empty exchanges query -> 422 ProblemDetail
    bad_range = await client.get(
        "/api/v1/universe/range",
        params={"start_date": "2023-01-01", "end_date": "2022-01-01"},
    )
    assert bad_range.status_code == 422
    assert bad_range.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert bad_range.json()["code"] == "validation_error"

    empty_ex = await client.get("/api/v1/universe?exchanges=")
    assert empty_ex.status_code == 422
    assert empty_ex.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert empty_ex.json()["code"] == "validation_error"
