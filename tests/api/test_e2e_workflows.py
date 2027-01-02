"""Cross-domain E2E workflow, full OpenAPI contract audit, and real pool/read-only verification."""

from __future__ import annotations

from uuid import uuid4

import httpx
import psycopg
import pytest

from sw.api.errors import PROBLEM_MEDIA_TYPE
from sw.api.main import create_app
from sw.core.config import Settings
from sw.core.database import get_postgres
from sw.core.database.postgres import PostgresClient
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork

from .conftest import UniqueFactory


@pytest.mark.integration
async def test_full_security_master_http_lifecycle(
    client: httpx.AsyncClient,
    uid: UniqueFactory,
) -> None:
    """Exercise cross-domain entity creation, transitions, resolution, lineage, filings, and universe."""
    cik = uid.cik()
    isin = uid.isin("US")
    exchange = uid.exchange("X")
    ticker_old = uid.ticker("OLD")
    ticker_new = uid.ticker("NEW")
    accession = uid.accession("23")

    # 1. Create issuer + history, then rename
    issuer_resp = await client.post(
        "/api/v1/issuers/with-history",
        json={
            "history": {
                "legal_name": f"Alpha Legacy {cik}",
                "cik": cik,
                "country": "US",
                "valid_from": "2018-01-01",
            }
        },
    )
    assert issuer_resp.status_code == 201
    issuer_id = issuer_resp.json()["issuer"]["issuer_id"]

    rename_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/history/transition",
        json={
            "legal_name": f"Alpha Holdings {cik}",
            "cik": cik,
            "country": "US",
            "effective_date": "2021-01-01",
        },
    )
    assert rename_resp.status_code == 200

    # 2. Create instrument + ISIN + listing + ticker, then change ticker
    inst_resp = await client.post(
        f"/api/v1/issuers/{issuer_id}/instruments",
        json={"security_type": "common_stock", "is_primary": True},
    )
    assert inst_resp.status_code == 201
    inst_id = inst_resp.json()["instrument_id"]

    ident_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/identifiers",
        json={
            "identifier_type": "ISIN",
            "identifier_value": isin,
            "valid_from": "2018-01-01",
        },
    )
    assert ident_resp.status_code == 201

    listing_resp = await client.post(
        f"/api/v1/instruments/{inst_id}/listings/with-ticker",
        json={
            "exchange": exchange,
            "currency": "USD",
            "is_primary": True,
            "listed_date": "2018-01-01",
            "ticker": ticker_old,
        },
    )
    assert listing_resp.status_code == 201
    listing_id = listing_resp.json()["listing"]["listing_id"]

    ticker_trans = await client.post(
        f"/api/v1/listings/{listing_id}/tickers/transition",
        json={"ticker": ticker_new, "effective_date": "2021-01-01"},
    )
    assert ticker_trans.status_code == 200

    # 3. Verify PIT resolution before and after transition
    pre_resp = await client.get(
        "/api/v1/resolve/ticker",
        params={"ticker": ticker_old, "exchange": exchange, "as_of": "2020-06-01"},
    )
    assert pre_resp.status_code == 200
    assert pre_resp.json()["legal_name"] == f"Alpha Legacy {cik}"
    assert pre_resp.json()["instrument_id"] == inst_id

    post_resp = await client.get(
        "/api/v1/resolve/ticker",
        params={"ticker": ticker_new, "exchange": exchange, "as_of": "2022-06-01"},
    )
    assert post_resp.status_code == 200
    assert post_resp.json()["legal_name"] == f"Alpha Holdings {cik}"
    assert post_resp.json()["instrument_id"] == inst_id

    # 4. Record merger into successor instrument and delist predecessor listing
    succ_issuer_resp = await client.post("/api/v1/issuers", json={})
    assert succ_issuer_resp.status_code == 201
    succ_issuer_id = succ_issuer_resp.json()["issuer_id"]

    succ_inst_resp = await client.post(
        f"/api/v1/issuers/{succ_issuer_id}/instruments",
        json={"security_type": "common_stock", "is_primary": True},
    )
    assert succ_inst_resp.status_code == 201
    succ_inst_id = succ_inst_resp.json()["instrument_id"]

    lineage_resp = await client.post(
        "/api/v1/lineage",
        json={
            "predecessor_instrument_id": inst_id,
            "successor_instrument_id": succ_inst_id,
            "event_type": "merger",
            "effective_date": "2023-07-01",
            "ratio": "0.5",
        },
    )
    assert lineage_resp.status_code == 201

    delist_resp = await client.post(
        f"/api/v1/listings/{listing_id}/delist",
        json={"delisted_date": "2023-07-01", "reason": "merger"},
    )
    assert delist_resp.status_code == 200

    eff_resp = await client.get(
        f"/api/v1/instruments/{inst_id}/lineage/effective",
        params={"as_of": "2024-01-01"},
    )
    assert eff_resp.status_code == 200
    eff = eff_resp.json()
    assert len(eff) == 1
    assert eff[0]["instrument_id"] == succ_inst_id
    assert eff[0]["cumulative_ratio"] == "0.5"

    # 5. Record filing and verify PIT cutoff
    filing_resp = await client.post(
        "/api/v1/filings",
        json={
            "issuer_id": issuer_id,
            "accession_number": accession,
            "filing_type": "8-K",
            "filing_date": "2023-07-01",
            "accepted_at": "2023-07-01T14:00:00Z",
        },
    )
    assert filing_resp.status_code == 201

    filings_resp = await client.get(
        f"/api/v1/issuers/{issuer_id}/filings",
        params={"as_of": "2023-07-01"},
    )
    assert filings_resp.status_code == 200
    assert len(filings_resp.json()) == 1

    # 6. Universe diff captures exit cleanly
    diff_resp = await client.get(
        "/api/v1/universe/diff",
        params={"from_date": "2022-06-01", "to_date": "2024-01-01", "exchanges": [exchange]},
    )
    assert diff_resp.status_code == 200
    removed_ids = {r["member"]["listing_id"] for r in diff_resp.json()["removed"]}
    assert listing_id in removed_ids


async def test_openapi_schema_complete_contract() -> None:
    """Assert the complete (method, path) contract and OpenAPI schema details without Postgres."""
    app = create_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as async_client:
        resp = await async_client.get("/openapi.json")
    assert resp.status_code == 200
    spec = resp.json()

    actual_operations = {
        (method.upper(), path)
        for path, ops in spec["paths"].items()
        for method in ops
        if method.lower() in {"get", "post", "put", "patch", "delete"}
    }
    expected_operations = {
        ("GET", "/"),
        ("GET", "/health"),
        # Issuers
        ("GET", "/api/v1/issuers"),
        ("GET", "/api/v1/issuers/summaries"),
        ("POST", "/api/v1/issuers"),
        ("POST", "/api/v1/issuers/with-history"),
        ("GET", "/api/v1/issuers/{issuer_id}"),
        ("PATCH", "/api/v1/issuers/{issuer_id}"),
        ("GET", "/api/v1/issuers/{issuer_id}/history"),
        ("POST", "/api/v1/issuers/{issuer_id}/history"),
        ("GET", "/api/v1/issuers/{issuer_id}/history/active"),
        ("POST", "/api/v1/issuers/{issuer_id}/history/transition"),
        ("POST", "/api/v1/issuers/{issuer_id}/history/close"),
        # Instruments & security identifiers
        ("POST", "/api/v1/issuers/{issuer_id}/instruments"),
        ("GET", "/api/v1/issuers/{issuer_id}/instruments"),
        ("GET", "/api/v1/instruments/{instrument_id}"),
        ("PATCH", "/api/v1/instruments/{instrument_id}"),
        ("POST", "/api/v1/issuers/{issuer_id}/instruments/{instrument_id}/set-primary"),
        ("GET", "/api/v1/instruments/{instrument_id}/identifiers"),
        ("POST", "/api/v1/instruments/{instrument_id}/identifiers"),
        ("POST", "/api/v1/instruments/{instrument_id}/identifiers/transition"),
        ("POST", "/api/v1/instruments/{instrument_id}/identifiers/close"),
        ("POST", "/api/v1/security-identifiers/{identifier_id}/close"),
        # Listings, tickers & listing identifiers
        ("POST", "/api/v1/instruments/{instrument_id}/listings"),
        ("POST", "/api/v1/instruments/{instrument_id}/listings/with-ticker"),
        ("GET", "/api/v1/instruments/{instrument_id}/listings"),
        ("GET", "/api/v1/listings/{listing_id}"),
        ("PATCH", "/api/v1/listings/{listing_id}"),
        ("POST", "/api/v1/instruments/{instrument_id}/listings/{listing_id}/set-primary"),
        ("POST", "/api/v1/listings/{listing_id}/delist"),
        ("GET", "/api/v1/listings/{listing_id}/tickers"),
        ("POST", "/api/v1/listings/{listing_id}/tickers"),
        ("GET", "/api/v1/listings/{listing_id}/tickers/active"),
        ("POST", "/api/v1/listings/{listing_id}/tickers/transition"),
        ("POST", "/api/v1/listings/{listing_id}/tickers/close"),
        ("GET", "/api/v1/listings/{listing_id}/identifiers"),
        ("POST", "/api/v1/listings/{listing_id}/identifiers"),
        ("POST", "/api/v1/listings/{listing_id}/identifiers/transition"),
        ("POST", "/api/v1/listings/{listing_id}/identifiers/close"),
        ("POST", "/api/v1/listing-identifiers/{listing_identifier_id}/close"),
        # Resolution
        ("GET", "/api/v1/resolve/ticker"),
        ("GET", "/api/v1/resolve/ticker/matches"),
        ("POST", "/api/v1/resolve/tickers/batch"),
        ("GET", "/api/v1/resolve/identifier"),
        ("POST", "/api/v1/resolve/identifiers/batch"),
        ("GET", "/api/v1/resolve/issuer/cik/{cik}"),
        # Lineage
        ("POST", "/api/v1/lineage"),
        ("GET", "/api/v1/lineage/{lineage_id}"),
        ("PATCH", "/api/v1/lineage/{lineage_id}"),
        ("GET", "/api/v1/instruments/{instrument_id}/lineage/successors"),
        ("GET", "/api/v1/instruments/{instrument_id}/lineage/predecessors"),
        ("GET", "/api/v1/instruments/{instrument_id}/lineage/graph"),
        ("GET", "/api/v1/instruments/{instrument_id}/lineage/paths"),
        ("GET", "/api/v1/instruments/{instrument_id}/lineage/effective"),
        # Filings
        ("POST", "/api/v1/filings"),
        ("PUT", "/api/v1/filings/by-accession/{accession_number}"),
        ("GET", "/api/v1/filings/by-accession/{accession_number}"),
        ("GET", "/api/v1/filings/{filing_id}"),
        ("PATCH", "/api/v1/filings/{filing_id}"),
        ("GET", "/api/v1/issuers/{issuer_id}/filings"),
        # Universe
        ("GET", "/api/v1/universe"),
        ("GET", "/api/v1/universe/range"),
        ("GET", "/api/v1/universe/diff"),
        ("GET", "/api/v1/universe/timeline"),
        # Corporate Actions & Lifecycle Maintenance
        ("POST", "/api/v1/corporate-actions/apply"),
        ("POST", "/api/v1/corporate-actions/replay"),
        ("GET", "/api/v1/corporate-actions/events"),
        ("GET", "/api/v1/corporate-actions/events/{event_id}"),
    }
    assert actual_operations == expected_operations

    # ProblemDetail and HealthResponse schemas are registered in OpenAPI components
    schemas = spec["components"]["schemas"]
    assert "ProblemDetail" in schemas
    assert "HealthResponse" in schemas
    assert "FilingUpsertResponse" in schemas
    assert "IssuerSummaryResponse" in schemas
    assert "IssuerSummaryPageResponse" in schemas
    assert "UniverseTimelineBucketResponse" in schemas
    assert "UniverseTimelineResponse" in schemas

    # PUT filing documents both 200 and 201
    put_responses = spec["paths"]["/api/v1/filings/by-accession/{accession_number}"]["put"][
        "responses"
    ]
    assert "200" in put_responses
    assert "201" in put_responses

    # Health documents 200 and 503 with HealthResponse
    health_responses = spec["paths"]["/health"]["get"]["responses"]
    assert "200" in health_responses
    assert "503" in health_responses
    assert (
        health_responses["200"]["content"]["application/json"]["schema"]["$ref"]
        == "#/components/schemas/HealthResponse"
    )

    # /lineage/paths direction only exposes forward & backward (not both)
    paths_params = spec["paths"]["/api/v1/instruments/{instrument_id}/lineage/paths"]["get"][
        "parameters"
    ]
    dir_param = next(p for p in paths_params if p["name"] == "direction")
    assert set(dir_param["schema"]["enum"]) == {"forward", "backward"}

    # /resolve/identifier documents valid FIGI schemes (not bare "FIGI")
    resolve_params = spec["paths"]["/api/v1/resolve/identifier"]["get"]["parameters"]
    id_type_param = next(p for p in resolve_params if p["name"] == "identifier_type")
    for scheme in ("FIGI_COMPOSITE", "SHARE_CLASS_FIGI", "FIGI_EXCHANGE"):
        assert scheme in id_type_param["description"]
    assert " FIGI," not in id_type_param["description"]


@pytest.mark.integration
async def test_pool_backed_read_only_uow_services_and_statement_timeout() -> None:
    """Verify real PostgresClient pool wiring, READ ONLY enforcement, and statement_timeout."""
    pg = PostgresClient(Settings())
    await pg.connect()
    app = create_app()
    app.dependency_overrides[get_postgres] = lambda: pg
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as pool_client:
            # Read-only UoW route (GET /issuers) works over real pool
            issuers_resp = await pool_client.get("/api/v1/issuers", params={"limit": 5})
            assert issuers_resp.status_code == 200
            assert isinstance(issuers_resp.json(), list)

            # Read-only universe service works over real pool
            uni_resp = await pool_client.get(
                "/api/v1/universe",
                params={"as_of": "2020-01-01"},
            )
            assert uni_resp.status_code == 200
            assert "members" in uni_resp.json()

            # Read-only resolution service works over real pool
            res_resp = await pool_client.get(
                "/api/v1/resolve/ticker",
                params={"ticker": "NONEXISTENT_POOL_999", "as_of": "2020-01-01"},
            )
            assert res_resp.status_code == 404
            assert res_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
            assert res_resp.json()["code"] == "entity_not_found"

            # Read-only lineage service works over real pool
            lin_resp = await pool_client.get(
                f"/api/v1/instruments/{uuid4()}/lineage/graph",
            )
            assert lin_resp.status_code == 404
            assert lin_resp.json()["code"] == "entity_not_found"

        # Verify PostgreSQL actually enforces READ ONLY on read_only=True UoW
        async with SecurityMasterUnitOfWork(pg, read_only=True, repeatable_read=True) as ro_uow:
            with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
                await ro_uow.issuers.create_issuer()

        # Verify statement_timeout cancels slow queries cleanly
        async with SecurityMasterUnitOfWork(
            pg,
            read_only=True,
            statement_timeout_ms=50,
        ) as to_uow:
            with pytest.raises(psycopg.errors.QueryCanceled):
                async with to_uow.connection.cursor() as cur:
                    await cur.execute("SELECT pg_sleep(0.5)")
    finally:
        app.dependency_overrides.clear()
        await pg.close()
