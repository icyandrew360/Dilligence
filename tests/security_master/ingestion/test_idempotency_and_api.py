"""PostgreSQL integration & E2E API tests for idempotent reference ingestion."""

from __future__ import annotations

from datetime import date
from typing import Any

import httpx

from sw.api.main import create_app
from sw.core.database.postgres import PostgresClient
from sw.core.ingestion.enums import IngestionMode, IngestionScope, RunStatus
from sw.security_master.domain.enums import SecurityType
from sw.security_master.ingestion.models import SecTickerEntry
from sw.security_master.ingestion.pipeline.orchestrator import ReferenceIngestionOrchestrator

from .conftest import (
    SyntheticNamespace,
    make_bundle,
    openfigi_result,
    snapshot_updated_at,
)


async def test_golden_fixture_idempotency_and_api_verification(
    ingestion_env: tuple[
        PostgresClient, ReferenceIngestionOrchestrator, SyntheticNamespace, list[Any]
    ],
) -> None:
    postgres, orch, ns, run_ids = ingestion_env

    # 1) Blue-chip with paginated filings.files[].filingFrom = 1994-01-26, formerNames (incl. 0-len),
    #    and a legacy pre-2002 filing missing acceptanceDateTime.
    cik_aapl = ns.next_cik()
    t_aapl = ns.ticker("AP")
    sub_aapl = {
        "cik": cik_aapl,
        "name": "Apple Test Inc.",
        "stateOfIncorporation": "CA",
        "formerNames": [
            {"name": "ZERO DAY INC", "from": "1995-01-01", "to": "1995-01-01"},
            {"name": "APPLE COMPUTER TEST INC", "from": "1994-01-26", "to": "2007-01-09"},
        ],
        "filings": {
            "recent": {
                "accessionNumber": [
                    ns.accession(cik_aapl, "000001"),
                    ns.accession(cik_aapl, "000002"),
                ],
                "form": ["10-K", "10-K"],
                "filingDate": ["2024-11-01", "1999-12-22"],
                "reportDate": ["2024-09-28", "1999-09-25"],
                "acceptanceDateTime": ["2024-11-01T16:30:00.000Z", ""],
                "primaryDocument": ["aapl-10k.htm", "aapl-1999.txt"],
            },
            "files": [
                {
                    "name": f"CIK{cik_aapl}-submissions-001.json",
                    "filingFrom": "1994-01-26",
                    "filingTo": "2010-01-01",
                }
            ],
        },
    }

    # 2) Multi-class Berkshire-like issuer (hyphenated BRK-A/BRK-B) + unsupported Warrant
    cik_brk = ns.next_cik()
    t_brk_a = f"BK{ns.tag[:3]}-A"
    t_brk_b = f"BK{ns.tag[:3]}-B"
    t_warrant = f"BK{ns.tag[:3]}-WT"
    sub_brk = {
        "cik": cik_brk,
        "name": "Berkshire Test Inc.",
        "stateOfIncorporation": "DE",
        "formerNames": [],
        "filings": {
            "recent": {
                "accessionNumber": [ns.accession(cik_brk, "000001")],
                "form": ["10-K"],
                "filingDate": ["2024-02-26"],
                "reportDate": ["2023-12-31"],
                "acceptanceDateTime": ["2024-02-26T13:05:00.000Z"],
                "primaryDocument": ["brk-10k.htm"],
            },
            "files": [],
        },
    }

    # 3) Foreign ADR issuer (SEC code X0 -> GB)
    cik_adr = ns.next_cik()
    t_adr = ns.ticker("AD")
    sub_adr = {
        "cik": cik_adr,
        "name": "BritCorp ADR PLC",
        "stateOfIncorporation": "X0",
        "formerNames": [],
        "filings": {
            "recent": {
                "accessionNumber": [ns.accession(cik_adr, "000001")],
                "form": ["20-F"],
                "filingDate": ["2024-03-15"],
                "reportDate": ["2023-12-31"],
                "acceptanceDateTime": ["2024-03-15T14:00:00.000Z"],
                "primaryDocument": ["20f.htm"],
            },
            "files": [],
        },
    }

    bundles = [
        make_bundle(
            cik=cik_aapl,
            submissions=sub_aapl,
            ticker_entries=[
                SecTickerEntry(
                    cik=cik_aapl, name="Apple Test Inc.", ticker=t_aapl, exchange="Nasdaq"
                )
            ],
        ),
        make_bundle(
            cik=cik_brk,
            submissions=sub_brk,
            ticker_entries=[
                SecTickerEntry(
                    cik=cik_brk, name="Berkshire Test Inc.", ticker=t_brk_a, exchange="NYSE"
                ),
                SecTickerEntry(
                    cik=cik_brk, name="Berkshire Test Inc.", ticker=t_brk_b, exchange="NYSE"
                ),
                SecTickerEntry(
                    cik=cik_brk, name="Berkshire Test Inc.", ticker=t_warrant, exchange="NYSE"
                ),
            ],
        ),
        make_bundle(
            cik=cik_adr,
            submissions=sub_adr,
            ticker_entries=[
                SecTickerEntry(
                    cik=cik_adr, name="BritCorp ADR PLC", ticker=t_adr, exchange="NYSE"
                )
            ],
        ),
    ]

    figi_map = dict(
        [
            openfigi_result(
                t_aapl,
                "XNAS",
                [
                    {
                        "figi": ns.figi("AAEX"),
                        "compositeFIGI": ns.figi("AACM"),
                        "shareClassFIGI": ns.figi("AASC"),
                        "ticker": t_aapl,
                        "name": "APPLE TEST INC",
                        "exchCode": "UW",
                        "securityType": "Common Stock",
                    }
                ],
            ),
            openfigi_result(
                t_brk_a,
                "XNYS",
                [
                    {
                        "figi": ns.figi("BAEX"),
                        "compositeFIGI": ns.figi("BACM"),
                        "shareClassFIGI": ns.figi("BASC"),
                        "ticker": t_brk_a.replace("-", "/"),
                        "name": "BERKSHIRE TEST INC-CL A",
                        "exchCode": "UN",
                        "securityType": "Common Stock",
                    }
                ],
            ),
            openfigi_result(
                t_brk_b,
                "XNYS",
                [
                    {
                        "figi": ns.figi("BBEX"),
                        "compositeFIGI": ns.figi("BBCM"),
                        "shareClassFIGI": ns.figi("BBSC"),
                        "ticker": t_brk_b.replace("-", "/"),
                        "name": "BERKSHIRE TEST INC-CL B",
                        "exchCode": "UN",
                        "securityType": "Common Stock",
                    }
                ],
            ),
            openfigi_result(
                t_warrant,
                "XNYS",
                [
                    {
                        "figi": ns.figi("WTEX"),
                        "compositeFIGI": ns.figi("WTCM"),
                        "shareClassFIGI": ns.figi("WTSC"),
                        "ticker": t_warrant,
                        "name": "BERKSHIRE TEST WARRANT",
                        "exchCode": "UN",
                        "securityType": "Warrant",
                    }
                ],
            ),
            openfigi_result(
                t_adr,
                "XNYS",
                [
                    {
                        "figi": ns.figi("ADEX"),
                        "compositeFIGI": ns.figi("ADCM"),
                        "shareClassFIGI": ns.figi("ADSC"),
                        "ticker": t_adr,
                        "name": "BRITCORP ADR PLC",
                        "exchCode": "UN",
                        "securityType": "ADR",
                    }
                ],
            ),
        ]
    )

    as_of = date(2025, 1, 15)

    # --- Run #1: Bootstrap ---
    run1 = await orch.run_bundles(
        mode=IngestionMode.BOOTSTRAP,
        scope=IngestionScope.SUBSET,
        as_of_date=as_of,
        bundles=bundles,
        openfigi_override_results=figi_map,
    )
    run_ids.append(run1.run_id)
    assert run1.status == RunStatus.SUCCEEDED
    assert run1.metrics_json["issuers_created"] == 3
    assert run1.metrics_json["instruments_created"] == 4
    assert run1.metrics_json["listings_created"] == 4
    assert run1.metrics_json["filings_inserted"] == 4
    assert run1.metrics_json["filings_synthesized_accepted_at"] == 1
    assert run1.metrics_json["quarantine_infos"] == 1

    snap_run1 = await snapshot_updated_at(postgres, ns.ciks)
    assert len(snap_run1["issuer"]) == 3
    assert len(snap_run1["issuer_history"]) == 4
    assert len(snap_run1["instrument"]) == 4
    assert len(snap_run1["listing"]) == 4
    assert len(snap_run1["filing"]) == 4

    # --- Run #2: Normal re-run (Layer 1 composite fingerprint short-circuit) ---
    run2 = await orch.run_bundles(
        mode=IngestionMode.INCREMENTAL,
        scope=IngestionScope.SUBSET,
        as_of_date=as_of,
        bundles=bundles,
        openfigi_override_results=figi_map,
    )
    run_ids.append(run2.run_id)
    assert run2.status == RunStatus.SUCCEEDED
    assert run2.metrics_json["issuers_skipped_unchanged"] == 3
    assert await snapshot_updated_at(postgres, ns.ciks) == snap_run1

    # --- Run #3: --force-reprocess (bypasses Layer 1; proves Layer 2/3 zero-churn idempotency) ---
    run3 = await orch.run_bundles(
        mode=IngestionMode.REPLAY,
        scope=IngestionScope.SUBSET,
        as_of_date=as_of,
        bundles=bundles,
        force_reprocess=True,
        openfigi_override_results=figi_map,
    )
    run_ids.append(run3.run_id)
    assert run3.status == RunStatus.SUCCEEDED
    assert run3.metrics_json["issuers_skipped_unchanged"] == 0
    assert run3.metrics_json["filings_inserted"] == 0
    assert run3.metrics_json["filings_updated"] == 0
    assert run3.metrics_json["filings_noop"] == 4
    assert await snapshot_updated_at(postgres, ns.ciks) == snap_run1

    # --- End-to-End API verification against live FastAPI app ---
    app = create_app()
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Resolve CIK with padded, unpadded, AND CIK-prefixed strings.
            r_cik_padded = await client.get(
                f"/api/v1/resolve/issuer/cik/{cik_aapl}",
                params={"as_of": "2025-01-15", "include_instruments": "true"},
            )
            assert r_cik_padded.status_code == 200
            assert r_cik_padded.json()["legal_name"] == "Apple Test Inc."
            assert r_cik_padded.json()["country"] == "US"
            assert len(r_cik_padded.json()["instruments"]) == 1

            r_cik_unpadded = await client.get(
                f"/api/v1/resolve/issuer/cik/{cik_aapl.lstrip('0')}",
                params={"as_of": "2000-06-01"},
            )
            assert r_cik_unpadded.status_code == 200
            assert r_cik_unpadded.json()["legal_name"] == "APPLE COMPUTER TEST INC"

            # listed_date anchored to 1994-01-26 via filings.files[].filingFrom,
            # so /api/v1/universe returns the listing even on a historical 2000-06-01 query.
            r_ticker = await client.get(
                "/api/v1/resolve/ticker",
                params={"ticker": t_aapl, "exchange": "XNAS", "as_of": "2000-06-01"},
            )
            assert r_ticker.status_code == 200
            assert r_ticker.json()["listed_date"] == "1994-01-26"

            r_uni = await client.get(
                "/api/v1/universe",
                params={"as_of": "2000-06-01", "exchanges": ["XNAS"]},
            )
            assert r_uni.status_code == 200
            uni_tickers = {m["ticker"] for m in r_uni.json()["members"]}
            assert t_aapl in uni_tickers

            # Verify ADR security_type and foreign country GB
            r_adr = await client.get(
                "/api/v1/resolve/ticker",
                params={"ticker": t_adr, "exchange": "XNYS", "as_of": "2025-01-15"},
            )
            assert r_adr.status_code == 200
            assert r_adr.json()["security_type"] == SecurityType.ADR
            assert r_adr.json()["country"] == "GB"
