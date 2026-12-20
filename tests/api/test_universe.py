"""End-to-end API tests for /api/v1/universe survivorship-bias-free routes."""

from __future__ import annotations

import httpx


async def _seed_universe(client: httpx.AsyncClient) -> dict[str, str]:
    # Survivor: listed 2018-01-01, still active
    b1 = (
        await client.post(
            "/api/v1/issuers/with-history",
            json={
                "history": {
                    "legal_name": "Survivor Inc.",
                    "country": "US",
                    "valid_from": "2018-01-01",
                }
            },
        )
    ).json()
    i1 = (
        await client.post(
            f"/api/v1/issuers/{b1['issuer']['issuer_id']}/instruments",
            json={"security_type": "common_stock", "is_primary": True},
        )
    ).json()["instrument_id"]
    l1 = (
        await client.post(
            f"/api/v1/instruments/{i1}/listings/with-ticker",
            json={
                "exchange": "XNAS",
                "currency": "USD",
                "is_primary": True,
                "listed_date": "2018-01-01",
                "ticker": "SURV",
            },
        )
    ).json()["listing"]["listing_id"]

    # Delisted company: listed 2018-01-01, delisted 2021-07-01 via merger
    b2 = (
        await client.post(
            "/api/v1/issuers/with-history",
            json={
                "history": {
                    "legal_name": "Acquired Corp.",
                    "country": "US",
                    "valid_from": "2018-01-01",
                }
            },
        )
    ).json()
    i2 = (
        await client.post(
            f"/api/v1/issuers/{b2['issuer']['issuer_id']}/instruments",
            json={"security_type": "common_stock", "is_primary": True},
        )
    ).json()["instrument_id"]
    l2 = (
        await client.post(
            f"/api/v1/instruments/{i2}/listings/with-ticker",
            json={
                "exchange": "XNAS",
                "currency": "USD",
                "is_primary": True,
                "listed_date": "2018-01-01",
                "ticker": "ACQD",
            },
        )
    ).json()["listing"]["listing_id"]
    await client.post(
        f"/api/v1/listings/{l2}/delist",
        json={"delisted_date": "2021-07-01", "reason": "merger"},
    )

    # New entrant: listed 2022-01-15
    b3 = (
        await client.post(
            "/api/v1/issuers/with-history",
            json={
                "history": {
                    "legal_name": "New Entrant Ltd.",
                    "country": "CA",
                    "valid_from": "2022-01-01",
                }
            },
        )
    ).json()
    i3 = (
        await client.post(
            f"/api/v1/issuers/{b3['issuer']['issuer_id']}/instruments",
            json={"security_type": "common_stock", "is_primary": True},
        )
    ).json()["instrument_id"]
    l3 = (
        await client.post(
            f"/api/v1/instruments/{i3}/listings/with-ticker",
            json={
                "exchange": "XNAS",
                "currency": "USD",
                "is_primary": True,
                "listed_date": "2022-01-15",
                "ticker": "NEWC",
            },
        )
    ).json()["listing"]["listing_id"]

    return {"surv": l1, "acqd": l2, "newc": l3}


async def test_universe_snapshot_range_and_diff(client: httpx.AsyncClient) -> None:
    ids = await _seed_universe(client)

    # Snapshot on 2020-06-01 includes both SURV and later-delisted ACQD (no survivorship bias!)
    snap_2020 = await client.get(
        "/api/v1/universe",
        params={"as_of": "2020-06-01", "exchanges": ["XNAS"]},
    )
    assert snap_2020.status_code == 200
    snap_ids = {m["listing_id"] for m in snap_2020.json()["members"]}
    assert ids["surv"] in snap_ids
    assert ids["acqd"] in snap_ids
    assert ids["newc"] not in snap_ids

    # Country filter
    ca_only = await client.get(
        "/api/v1/universe",
        params={"as_of": "2023-01-01", "exchanges": ["XNAS"], "countries": ["CA"]},
    )
    assert ca_only.status_code == 200
    ca_ids = {m["listing_id"] for m in ca_only.json()["members"]}
    assert ids["newc"] in ca_ids
    assert ids["surv"] not in ca_ids

    # Range query masks future delisting metadata beyond end_date (no look-ahead bias)
    rng = await client.get(
        "/api/v1/universe/range",
        params={"start_date": "2020-01-01", "end_date": "2020-12-31", "exchanges": ["XNAS"]},
    )
    assert rng.status_code == 200
    by_id = {m["listing_id"]: m for m in rng.json()}
    assert by_id[ids["acqd"]]["delisted_date"] is None
    assert by_id[ids["acqd"]]["delisting_reason"] is None

    # Diff between 2020-06-01 and 2023-01-01 captures NEWC addition and ACQD merger exit
    diff = await client.get(
        "/api/v1/universe/diff",
        params={"from_date": "2020-06-01", "to_date": "2023-01-01", "exchanges": ["XNAS"]},
    )
    assert diff.status_code == 200
    diff_body = diff.json()
    added_ids = {m["listing_id"] for m in diff_body["added"]}
    removed_map = {r["member"]["listing_id"]: r for r in diff_body["removed"]}
    assert ids["newc"] in added_ids
    assert ids["acqd"] in removed_map
    assert removed_map[ids["acqd"]]["delisted_date"] == "2021-07-01"
    assert removed_map[ids["acqd"]]["delisting_reason"] == "merger"

    # Invalid date range -> 422
    bad_range = await client.get(
        "/api/v1/universe/range",
        params={"start_date": "2023-01-01", "end_date": "2022-01-01"},
    )
    assert bad_range.status_code == 422
    assert bad_range.json()["code"] == "validation_error"
