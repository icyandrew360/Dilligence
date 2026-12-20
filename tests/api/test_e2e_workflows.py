"""Full cross-domain E2E workflows, OpenAPI audit, and real pool-backed smoke test."""

from __future__ import annotations

import httpx

from sw.api.main import create_app
from sw.security_master.database.config import Settings
from sw.security_master.database.db import get_postgres
from sw.security_master.database.db.postgres import PostgresClient


async def test_full_security_master_http_lifecycle(client: httpx.AsyncClient) -> None:
    """Exercise entity creation, transitions, PIT resolution, lineage, filings, and universe."""
    # 1. Create issuer + history, then rename
    issuer_bundle = (
        await client.post(
            "/api/v1/issuers/with-history",
            json={
                "history": {
                    "legal_name": "Alpha Legacy Inc.",
                    "cik": "0009990001",
                    "country": "US",
                    "valid_from": "2018-01-01",
                }
            },
        )
    ).json()
    issuer_id = issuer_bundle["issuer"]["issuer_id"]

    await client.post(
        f"/api/v1/issuers/{issuer_id}/history/transition",
        json={
            "legal_name": "Alpha Holdings Corp.",
            "cik": "0009990001",
            "country": "US",
            "effective_date": "2021-01-01",
        },
    )

    # 2. Create instrument + ISIN + listing + ticker, then change ticker
    inst = (
        await client.post(
            f"/api/v1/issuers/{issuer_id}/instruments",
            json={"security_type": "common_stock", "is_primary": True},
        )
    ).json()
    inst_id = inst["instrument_id"]

    await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers",
        json={
            "identifier_type": "ISIN",
            "identifier_value": "US0009990001",
            "valid_from": "2018-01-01",
        },
    )

    listing_bundle = (
        await client.post(
            f"/api/v1/instruments/{inst_id}/listings/with-ticker",
            json={
                "exchange": "XNAS",
                "currency": "USD",
                "is_primary": True,
                "listed_date": "2018-01-01",
                "ticker": "ALPH",
            },
        )
    ).json()
    listing_id = listing_bundle["listing"]["listing_id"]

    await client.post(
        f"/api/v1/listings/{listing_id}/tickers/transition",
        json={"ticker": "ALHC", "effective_date": "2021-01-01"},
    )

    # 3. Verify PIT resolution before and after transition
    pre = (
        await client.get(
            "/api/v1/resolve/ticker",
            params={"ticker": "ALPH", "exchange": "XNAS", "as_of": "2020-06-01"},
        )
    ).json()
    assert pre["legal_name"] == "Alpha Legacy Inc."
    assert pre["instrument_id"] == inst_id

    post = (
        await client.get(
            "/api/v1/resolve/ticker",
            params={"ticker": "ALHC", "exchange": "XNAS", "as_of": "2022-06-01"},
        )
    ).json()
    assert post["legal_name"] == "Alpha Holdings Corp."
    assert post["instrument_id"] == inst_id

    # 4. Record merger into successor instrument and delist predecessor listing
    succ_issuer = (await client.post("/api/v1/issuers", json={})).json()["issuer_id"]
    succ_inst = (
        await client.post(
            f"/api/v1/issuers/{succ_issuer}/instruments",
            json={"security_type": "common_stock", "is_primary": True},
        )
    ).json()["instrument_id"]

    await client.post(
        "/api/v1/lineage",
        json={
            "predecessor_instrument_id": inst_id,
            "successor_instrument_id": succ_inst,
            "event_type": "merger",
            "effective_date": "2023-07-01",
            "ratio": "0.5",
        },
    )
    await client.post(
        f"/api/v1/listings/{listing_id}/delist",
        json={"delisted_date": "2023-07-01", "reason": "merger"},
    )

    eff = (
        await client.get(
            f"/api/v1/instruments/{inst_id}/lineage/effective",
            params={"as_of": "2024-01-01"},
        )
    ).json()
    assert len(eff) == 1
    assert eff[0]["instrument_id"] == succ_inst
    assert eff[0]["cumulative_ratio"] == "0.5"

    # 5. Record filing and verify PIT cutoff
    await client.post(
        "/api/v1/filings",
        json={
            "issuer_id": issuer_id,
            "accession_number": "0009990001-23-000001",
            "filing_type": "8-K",
            "filing_date": "2023-07-01",
            "accepted_at": "2023-07-01T14:00:00Z",
        },
    )
    filings = (
        await client.get(
            f"/api/v1/issuers/{issuer_id}/filings",
            params={"as_of": "2023-07-01"},
        )
    ).json()
    assert len(filings) == 1

    # 6. Universe diff captures exit cleanly
    diff = (
        await client.get(
            "/api/v1/universe/diff",
            params={"from_date": "2022-06-01", "to_date": "2024-01-01", "exchanges": ["XNAS"]},
        )
    ).json()
    removed_ids = {r["member"]["listing_id"] for r in diff["removed"]}
    assert listing_id in removed_ids


async def test_openapi_schema_exposes_all_v1_routes(client: httpx.AsyncClient) -> None:
    resp = await client.get("/openapi.json")
    assert resp.status_code == 200
    paths = set(resp.json()["paths"].keys())
    expected_prefixes = (
        "/api/v1/issuers",
        "/api/v1/instruments/{instrument_id}",
        "/api/v1/listings/{listing_id}",
        "/api/v1/resolve/ticker",
        "/api/v1/resolve/tickers/batch",
        "/api/v1/resolve/identifier",
        "/api/v1/resolve/identifiers/batch",
        "/api/v1/resolve/issuer/cik/{cik}",
        "/api/v1/lineage",
        "/api/v1/filings",
        "/api/v1/universe",
        "/api/v1/universe/range",
        "/api/v1/universe/diff",
    )
    for expected in expected_prefixes:
        assert expected in paths


async def test_pool_backed_read_only_service_wiring() -> None:
    """Verify real PostgresClient pool -> FastAPI Depends -> READ ONLY service transaction."""
    pg = PostgresClient(Settings())
    await pg.connect()
    app = create_app()
    app.dependency_overrides[get_postgres] = lambda: pg
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as pool_client:
            # Read-only universe query executes cleanly over real pool
            uni_resp = await pool_client.get(
                "/api/v1/universe",
                params={"as_of": "2020-01-01"},
            )
            assert uni_resp.status_code == 200
            assert "members" in uni_resp.json()

            # Read-only resolution miss cleanly returns 404 RFC 9457
            res_resp = await pool_client.get(
                "/api/v1/resolve/ticker",
                params={"ticker": "NONEXISTENT_XYZ_999", "as_of": "2020-01-01"},
            )
            assert res_resp.status_code == 404
            assert res_resp.json()["code"] == "entity_not_found"
    finally:
        app.dependency_overrides.clear()
        await pg.close()
