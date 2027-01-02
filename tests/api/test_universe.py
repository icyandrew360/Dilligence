"""End-to-end API tests for /api/v1/universe survivorship-bias-free routes."""

from __future__ import annotations

from datetime import UTC, date, datetime

import httpx
import pytest
from psycopg import AsyncConnection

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


async def _clear_listings(db_conn: AsyncConnection) -> None:
    """Clear reference.listing inside the rolled-back test transaction for deterministic counts."""
    async with db_conn.cursor() as cur:
        await cur.execute("DELETE FROM reference.listing_ticker")
        await cur.execute("DELETE FROM reference.listing_identifier")
        await cur.execute("DELETE FROM reference.listing")


async def test_universe_timeline_density_evolution_grains_and_overrides(
    client: httpx.AsyncClient,
    db_conn: AsyncConnection,
    uid: UniqueFactory,
) -> None:
    await _clear_listings(db_conn)
    s = await _seed_universe(client, uid)

    # Also add edge-case listings that must be ignored:
    # - NULL listed_date
    # - empty half-open interval (listed_date == delisted_date)
    null_date_resp = await client.post(
        f"/api/v1/instruments/{s['surv_inst']}/listings",
        json={
            "exchange": uid.exchange("N"),
            "currency": "USD",
            "is_primary": False,
            "listed_date": None,
        },
    )
    assert null_date_resp.status_code == 201

    empty_interval_resp = await client.post(
        f"/api/v1/instruments/{s['surv_inst']}/listings",
        json={
            "exchange": uid.exchange("E"),
            "currency": "USD",
            "is_primary": False,
            "listed_date": "2010-03-01",
            "delisted_date": "2010-03-01",
            "delisting_reason": "voluntary",
        },
    )
    assert empty_interval_resp.status_code == 201

    # Seeded valid listings in reference.listing:
    # - surv:     [2018-01-01, inf)  (inst1)
    # - surv_alt: [2018-06-01, inf)  (inst1 — dual-listed!)
    # - acqd:     [2018-01-01, 2021-07-01) (inst2, delisted via merger)
    # - newc:     [2022-01-15, inf)  (inst3)
    #
    # Default query (omitted start_date/end_date/buckets/grain):
    # - start_date snapped to 2018-01-01 (ignoring 2010 empty interval)
    # - end_date defaults to UTC today
    # - 48 chronological buckets
    today_utc = datetime.now(UTC).date()
    default_resp = await client.get("/api/v1/universe/timeline")
    assert default_resp.status_code == 200
    default_body = default_resp.json()
    assert default_body["earliest_listed_date"] == "2018-01-01"
    assert default_body["start_date"] == "2018-01-01"
    assert default_body["end_date"] == today_utc.isoformat()
    assert default_body["grain"] == "listing"
    assert default_body["max_active_count"] == 3
    assert len(default_body["buckets"]) == 48
    bucket_dates = [b["bucket_date"] for b in default_body["buckets"]]
    assert bucket_dates == sorted(bucket_dates)
    assert bucket_dates[0] == "2018-01-01"
    assert bucket_dates[-1] == today_utc.isoformat()

    # Explicit window [2018-01-01, 2023-07-01] with 12 buckets (half-year cadence):
    # Verify exact IPO & delisting count evolution for listing grain vs instrument grain.
    listing_resp = await client.get(
        "/api/v1/universe/timeline",
        params={
            "start_date": "2018-01-01",
            "end_date": "2023-07-01",
            "buckets": 12,
            "grain": "listing",
        },
    )
    assert listing_resp.status_code == 200
    listing_body = listing_resp.json()
    assert listing_body["start_date"] == "2018-01-01"
    assert listing_body["end_date"] == "2023-07-01"
    assert listing_body["earliest_listed_date"] == "2018-01-01"
    assert listing_body["grain"] == "listing"
    assert listing_body["max_active_count"] == 3
    assert len(listing_body["buckets"]) == 12

    def _expected_listing_count(d: date) -> int:
        count = 0
        if d >= date(2018, 1, 1):
            count += 1  # surv
        if d >= date(2018, 6, 1):
            count += 1  # surv_alt
        if date(2018, 1, 1) <= d < date(2021, 7, 1):
            count += 1  # acqd
        if d >= date(2022, 1, 15):
            count += 1  # newc
        return count

    def _expected_instrument_count(d: date) -> int:
        count = 0
        if d >= date(2018, 1, 1):
            count += 1  # inst1 (surv + surv_alt deduplicated)
        if date(2018, 1, 1) <= d < date(2021, 7, 1):
            count += 1  # inst2 (acqd)
        if d >= date(2022, 1, 15):
            count += 1  # inst3 (newc)
        return count

    for bucket in listing_body["buckets"]:
        d = date.fromisoformat(bucket["bucket_date"])
        assert bucket["active_count"] == _expected_listing_count(d)

    # Confirm listing counts actually fluctuate across IPOs/delistings (2 -> 3 -> 2 -> 3)
    listing_counts = [b["active_count"] for b in listing_body["buckets"]]
    assert listing_counts[0] == 2  # 2018-01-01: surv + acqd
    assert 3 in listing_counts  # 2018-06-01..2021-06-30: surv + surv_alt + acqd
    assert any(
        b["active_count"] == 2
        for b in listing_body["buckets"]
        if "2021-07-01" <= b["bucket_date"] < "2022-01-15"
    )
    assert listing_counts[-1] == 3  # 2023-07-01: surv + surv_alt + newc

    # Distinct instrument grain deduplicates dual-listed inst1
    inst_resp = await client.get(
        "/api/v1/universe/timeline",
        params={
            "start_date": "2018-01-01",
            "end_date": "2023-07-01",
            "buckets": 12,
            "grain": "instrument",
        },
    )
    assert inst_resp.status_code == 200
    inst_body = inst_resp.json()
    assert inst_body["grain"] == "instrument"
    assert inst_body["max_active_count"] == 2
    assert len(inst_body["buckets"]) == 12
    for bucket in inst_body["buckets"]:
        d = date.fromisoformat(bucket["bucket_date"])
        assert bucket["active_count"] == _expected_instrument_count(d)

    # When start_date is omitted and end_date precedes earliest_listed_date, fall back cleanly
    pre_history_resp = await client.get(
        "/api/v1/universe/timeline",
        params={"end_date": "2015-06-30", "buckets": 12},
    )
    assert pre_history_resp.status_code == 200
    pre_body = pre_history_resp.json()
    assert pre_body["earliest_listed_date"] == "2018-01-01"
    assert pre_body["start_date"] == "2005-01-01"
    assert pre_body["end_date"] == "2015-06-30"
    assert pre_body["max_active_count"] == 0
    assert all(b["active_count"] == 0 for b in pre_body["buckets"])


async def test_universe_timeline_empty_database_and_validation_errors(
    client: httpx.AsyncClient,
    db_conn: AsyncConnection,
) -> None:
    await _clear_listings(db_conn)

    today_utc = datetime.now(UTC).date()
    empty_resp = await client.get("/api/v1/universe/timeline")
    assert empty_resp.status_code == 200
    body = empty_resp.json()
    assert body["earliest_listed_date"] is None
    assert body["max_active_count"] == 0
    assert body["grain"] == "listing"
    assert body["end_date"] == today_utc.isoformat()
    assert body["start_date"] == date(today_utc.year - 10, 1, 1).isoformat()
    assert len(body["buckets"]) == 48
    assert body["buckets"][0]["bucket_date"] == body["start_date"]
    assert body["buckets"][-1]["bucket_date"] == body["end_date"]
    assert all(b["active_count"] == 0 for b in body["buckets"])

    # Invalid query bounds -> RFC 9457 422
    bad_dates = await client.get(
        "/api/v1/universe/timeline",
        params={"start_date": "2024-01-01", "end_date": "2023-01-01"},
    )
    assert bad_dates.status_code == 422
    assert bad_dates.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert bad_dates.json()["code"] == "validation_error"

    too_few = await client.get("/api/v1/universe/timeline", params={"buckets": 11})
    assert too_few.status_code == 422
    assert too_few.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert too_few.json()["code"] == "validation_error"

    too_many = await client.get("/api/v1/universe/timeline", params={"buckets": 121})
    assert too_many.status_code == 422
    assert too_many.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert too_many.json()["code"] == "validation_error"
