"""Overarching end-to-end acceptance suite for the Security Master feature.

Drives real ingestion entrypoints (HTTP connectors, bulk ZIP bootstrap, corporate action file
archival/replay, and standalone CLI subprocesses) against local loopback fakes for SEC EDGAR and
OpenFIGI, and verifies every workflow through the UI-facing FastAPI HTTP boundary.
"""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest

from sw.core.audit.enums import IngestionMode, RunStatus
from tests.acceptance.security_master.conftest import SecurityMasterAcceptanceEnv
from tests.acceptance.security_master.world import (
    CompanySpec,
    FilingSpec,
    FormerNameSpec,
    PaginatedFilingsSpec,
    TickerListingSpec,
    make_openfigi_item,
    serialize_corporate_actions,
)

pytestmark = [pytest.mark.acceptance, pytest.mark.integration]


async def test_bootstrap_http_and_zip_enrichment_through_ui_endpoints(
    sm_env: SecurityMasterAcceptanceEnv,
) -> None:
    """Scenario 1: Live HTTP + bulk ZIP bootstrap -> full UI-facing FastAPI read surface."""
    world = sm_env.world

    # 1. Blue-chip issuer with formerNames, paginated 1994 archive, legacy pre-2002 filing
    #    missing acceptanceDateTime, non-core Form 4, and OpenFIGI composite-'US' trap.
    cik_aapl = "0000320193"
    world.add_company(
        CompanySpec(
            cik=cik_aapl,
            legal_name="Apple Acceptance Inc.",
            state_of_incorporation="CA",
            former_names=[
                FormerNameSpec("ZERO DAY ARTIFACT INC", "1996-01-01", "1996-01-01"),
                FormerNameSpec("APPLE COMPUTER ACCEPTANCE INC", "1994-01-26", "2007-01-09"),
            ],
            recent_filings=[
                FilingSpec(
                    accession_number="0000320193-24-000123",
                    form="10-K",
                    filing_date="2024-11-01",
                    report_date="2024-09-28",
                    accepted_at="2024-11-01T16:30:00.000Z",
                    primary_document="aapl-20240928.htm",
                ),
                FilingSpec(
                    accession_number="0000320193-99-000001",
                    form="10-K",
                    filing_date="1999-12-22",
                    report_date="1999-09-25",
                    accepted_at="",  # pre-2002 missing acceptanceDateTime -> conservative 23:59:59 ET
                    primary_document="aapl-1999.txt",
                ),
                FilingSpec(
                    accession_number="0000320193-24-000999",
                    form="4",  # non-core form filtered by default
                    filing_date="2024-11-05",
                    accepted_at="2024-11-05T21:00:00.000Z",
                    primary_document="form4.xml",
                ),
            ],
            paginated_pages=[
                PaginatedFilingsSpec(
                    filename=f"CIK{cik_aapl}-submissions-001.json",
                    filing_from="1994-01-26",
                    filing_to="2010-01-01",
                    filings=(
                        FilingSpec(
                            accession_number="0000320193-94-000001",
                            form="10-K",
                            filing_date="1994-01-26",
                            report_date="1993-09-24",
                            accepted_at="1994-01-26T22:00:00.000Z",
                            primary_document="aapl-1994.txt",
                        ),
                    ),
                )
            ],
            listings=[
                TickerListingSpec(
                    ticker="AAPL",
                    sec_exchange="Nasdaq",
                    openfigi_items=(
                        # Composite 'US' and foreign 'GR' must be ignored in favor of Nasdaq 'UW'
                        make_openfigi_item(
                            ticker="AAPL",
                            name="APPLE ACCEPTANCE INC",
                            exch_code="US",
                            figi="BBG000B9XRY4",
                            composite_figi="BBG000B9XRY4",
                            share_class_figi="BBG001S5N8V8",
                        ),
                        make_openfigi_item(
                            ticker="AAPL",
                            name="APPLE ACCEPTANCE INC",
                            exch_code="GR",
                            figi="BBG000B9Y999",
                            composite_figi="BBG000B9Y998",
                            share_class_figi="BBG001S5N8V8",
                        ),
                        make_openfigi_item(
                            ticker="AAPL",
                            name="APPLE ACCEPTANCE INC",
                            exch_code="UW",
                            figi="BBG000B9Y5X2",
                            composite_figi="BBG000B9XRY4",
                            share_class_figi="BBG001S5N8V8",
                        ),
                    ),
                )
            ],
        )
    )

    # 2. Multi-class issuer (hyphenated BRK-A / BRK-B -> OpenFIGI BRK/A / BRK/B) + unsupported Warrant
    cik_brk = "0001067983"
    world.add_company(
        CompanySpec(
            cik=cik_brk,
            legal_name="Berkshire Acceptance Inc.",
            state_of_incorporation="DE",
            recent_filings=[
                FilingSpec(
                    accession_number="0001067983-24-000010",
                    form="10-K",
                    filing_date="2024-02-26",
                    report_date="2023-12-31",
                    accepted_at="2024-02-26T13:05:00.000Z",
                )
            ],
            listings=[
                TickerListingSpec(
                    ticker="BRK-A",
                    sec_exchange="NYSE",
                    openfigi_exch_code="UN",
                    openfigi_items=(
                        make_openfigi_item(
                            ticker="BRK/A",
                            name="BERKSHIRE ACCEPTANCE INC-CL A",
                            exch_code="UN",
                            figi="BBG000DWG505",
                            composite_figi="BBG000DWG4Z0",
                            share_class_figi="BBG001S5PQL7",
                        ),
                    ),
                ),
                TickerListingSpec(
                    ticker="BRK-B",
                    sec_exchange="NYSE",
                    openfigi_exch_code="UN",
                    openfigi_items=(
                        make_openfigi_item(
                            ticker="BRK/B",
                            name="BERKSHIRE ACCEPTANCE INC-CL B",
                            exch_code="UN",
                            figi="BBG000DWG6J3",
                            composite_figi="BBG000DWG6G6",
                            share_class_figi="BBG001S5PQK8",
                        ),
                    ),
                ),
                TickerListingSpec(
                    ticker="BRK-WT",
                    sec_exchange="NYSE",
                    openfigi_exch_code="UN",
                    openfigi_items=(
                        make_openfigi_item(
                            ticker="BRK/WT",
                            name="BERKSHIRE ACCEPTANCE WARRANT",
                            exch_code="UN",
                            figi="BBG000WRNT01",
                            composite_figi="BBG000WRNT02",
                            share_class_figi="BBG000WRNT03",
                            security_type="Warrant",
                        ),
                    ),
                ),
            ],
        )
    )

    # 3. Foreign ADR issuer (SEC stateOfIncorporation 'X0' -> ISO 'GB')
    cik_adr = "0001122334"
    world.add_company(
        CompanySpec(
            cik=cik_adr,
            legal_name="BritCorp ADR PLC",
            state_of_incorporation="X0",
            recent_filings=[
                FilingSpec(
                    accession_number="0001122334-24-000001",
                    form="20-F",
                    filing_date="2024-03-15",
                    report_date="2023-12-31",
                    accepted_at="2024-03-15T14:00:00.000Z",
                )
            ],
            listings=[
                TickerListingSpec(
                    ticker="BRIT",
                    sec_exchange="NYSE",
                    openfigi_exch_code="UN",
                    openfigi_items=(
                        make_openfigi_item(
                            ticker="BRIT",
                            name="BRITCORP ADR PLC",
                            exch_code="UN",
                            figi="BBG000BRITEX",
                            composite_figi="BBG000BRITCM",
                            share_class_figi="BBG000BRITSC",
                            security_type="ADR",
                        ),
                    ),
                )
            ],
        )
    )

    # 4. Fallback-ticker issuer absent from company_tickers_exchange.json
    cik_fb = "0001999888"
    world.add_company(
        CompanySpec(
            cik=cik_fb,
            legal_name="Fallback Ticker Corp",
            state_of_incorporation="NY",
            recent_filings=[
                FilingSpec(
                    accession_number="0001999888-24-000001",
                    form="10-K",
                    filing_date="2024-03-10",
                    report_date="2023-12-31",
                    accepted_at="2024-03-10T16:00:00.000Z",
                )
            ],
            listings=[
                TickerListingSpec(
                    ticker="FLBK",
                    sec_exchange="NYSE",
                    openfigi_exch_code="UN",
                    in_company_tickers=False,
                    in_submissions_fallback=True,
                    openfigi_items=(
                        make_openfigi_item(
                            ticker="FLBK",
                            name="FALLBACK TICKER CORP",
                            exch_code="UN",
                            figi="BBG000FLBKEX",
                            composite_figi="BBG000FLBKCM",
                            share_class_figi="BBG000FLBKSC",
                        ),
                    ),
                )
            ],
        )
    )

    sm_env.sync_world()

    # Drive real HTTP live bootstrap via unmodified connectors
    orch = sm_env.build_reference_orchestrator()
    run_http = await orch.run_live(
        mode=IngestionMode.BOOTSTRAP,
        as_of_date=date(2025, 1, 15),
        ciks=[cik_aapl, cik_brk, cik_adr, cik_fb],
    )
    assert run_http.status == RunStatus.SUCCEEDED
    assert run_http.metrics_json["issuers_created"] == 4
    assert run_http.metrics_json["instruments_created"] == 5  # AAPL + BRK-A + BRK-B + BRIT + FLBK
    assert run_http.metrics_json["listings_created"] == 5
    assert run_http.metrics_json["filings_inserted"] == 6  # Form 4 excluded; paginated 1994 included
    assert run_http.metrics_json["filings_synthesized_accepted_at"] == 1
    assert run_http.metrics_json["quarantine_infos"] == 1  # BRK-WT unsupported warrant
    assert run_http.metrics_json["openfigi_api_requests"] >= 1

    # Confirm real HTTP calls carried SEC User-Agent and hit paginated archive + OpenFIGI
    sm_env.sec.assert_requested(
        "GET",
        "/files/company_tickers_exchange.json",
        header_present="User-Agent",
    )
    sm_env.sec.assert_requested(
        "GET",
        f"/submissions/CIK{cik_aapl}-submissions-001.json",
        header_present="User-Agent",
    )
    sm_env.openfigi.assert_requested("POST", "/v3/mapping", header_present="X-OPENFIGI-APIKEY")

    # Also exercise bulk submissions.zip download over HTTP for a newly added 5th company
    cik_zip = "0002223334"
    world.add_company(
        CompanySpec(
            cik=cik_zip,
            legal_name="ZipStream Holdings Inc.",
            state_of_incorporation="WA",
            recent_filings=[
                FilingSpec(
                    accession_number="0002223334-24-000001",
                    form="10-K",
                    filing_date="2024-04-01",
                    report_date="2023-12-31",
                    accepted_at="2024-04-01T17:00:00.000Z",
                )
            ],
            listings=[
                TickerListingSpec(
                    ticker="ZIPS",
                    sec_exchange="Nasdaq",
                    openfigi_items=(
                        make_openfigi_item(
                            ticker="ZIPS",
                            name="ZIPSTREAM HOLDINGS INC",
                            exch_code="UQ",
                            figi="BBG000ZIPSEX",
                            composite_figi="BBG000ZIPSCM",
                            share_class_figi="BBG000ZIPSSC",
                        ),
                    ),
                )
            ],
        )
    )
    sm_env.sync_world()
    sm_env.sec.set_extra_zip_member("README.txt", b"non-cik file ignored cleanly")

    run_zip = await orch.run_live(
        mode=IngestionMode.BOOTSTRAP,
        as_of_date=date(2025, 1, 15),
    )
    assert run_zip.status == RunStatus.SUCCEEDED
    assert run_zip.metrics_json["issuers_created"] == 1
    sm_env.sec.assert_requested(
        "GET",
        "/Archives/edgar/daily-index/bulkdata/submissions.zip",
        header_present="User-Agent",
    )

    api = sm_env.api

    # --- UI Boundary Verification: Meta & Health ---
    root_body = await api.get_json("/")
    assert root_body["service"] == "dilligence"
    assert root_body["api_v1"] == "/api/v1"

    health_resp = await api.get("/health")
    api.assert_status(health_resp, (200, 503))
    health_body = health_resp.json()
    assert health_body["services"]["postgres"]["ok"] is True

    # --- UI Boundary Verification: Issuers, History, Instruments, Listings ---
    all_issuers = await api.get_json("/api/v1/issuers", params={"limit": 50})
    assert len(all_issuers) == 5

    gb_issuers = await api.get_json("/api/v1/issuers", params={"country": "GB", "as_of": "2025-01-15"})
    assert len(gb_issuers) == 1

    search_aapl = await api.get_json("/api/v1/issuers", params={"q": "Apple Acceptance"})
    assert len(search_aapl) == 1
    aapl_issuer_id = search_aapl[0]["issuer_id"]

    aapl_detail = await api.get_json(f"/api/v1/issuers/{aapl_issuer_id}")
    assert aapl_detail["status"] == "active"

    aapl_hist_all = await api.get_json(f"/api/v1/issuers/{aapl_issuer_id}/history")
    assert [h["legal_name"] for h in aapl_hist_all] == [
        "APPLE COMPUTER ACCEPTANCE INC",
        "Apple Acceptance Inc.",
    ]
    aapl_hist_active = await api.get_json(f"/api/v1/issuers/{aapl_issuer_id}/history/active")
    assert aapl_hist_active["legal_name"] == "Apple Acceptance Inc."
    assert aapl_hist_active["valid_to"] is None

    aapl_insts = await api.get_json(f"/api/v1/issuers/{aapl_issuer_id}/instruments")
    assert len(aapl_insts) == 1
    aapl_inst_id = aapl_insts[0]["instrument_id"]
    assert aapl_insts[0]["share_class_figi"] == "BBG001S5N8V8"

    aapl_sec_ids = await api.get_json(f"/api/v1/instruments/{aapl_inst_id}/identifiers")
    assert {(i["identifier_type"], i["identifier_value"]) for i in aapl_sec_ids} == {
        ("FIGI_COMPOSITE", "BBG000B9XRY4")
    }

    aapl_listings = await api.get_json(f"/api/v1/instruments/{aapl_inst_id}/listings")
    assert len(aapl_listings) == 1
    aapl_listing_id = aapl_listings[0]["listing_id"]
    assert aapl_listings[0]["exchange"] == "XNAS"
    assert aapl_listings[0]["listed_date"] == "1994-01-26"

    aapl_active_ticker = await api.get_json(f"/api/v1/listings/{aapl_listing_id}/tickers/active")
    assert aapl_active_ticker["ticker"] == "AAPL"

    aapl_lst_ids = await api.get_json(f"/api/v1/listings/{aapl_listing_id}/identifiers")
    assert {(i["identifier_type"], i["identifier_value"]) for i in aapl_lst_ids} == {
        ("FIGI_EXCHANGE", "BBG000B9Y5X2")
    }

    # --- UI Boundary Verification: Resolution (CIK, Ticker, Identifier, Batch) ---
    for cik_variant in (cik_aapl, "320193", f"CIK{cik_aapl}"):
        resolved_cik = await api.get_json(
            f"/api/v1/resolve/issuer/cik/{cik_variant}",
            params={"as_of": "2025-01-15", "include_instruments": "true"},
        )
        assert resolved_cik["issuer_id"] == aapl_issuer_id
        assert resolved_cik["legal_name"] == "Apple Acceptance Inc."
        assert len(resolved_cik["instruments"]) == 1

    resolved_historical_cik = await api.get_json(
        f"/api/v1/resolve/issuer/cik/{cik_aapl}",
        params={"as_of": "2000-06-01"},
    )
    assert resolved_historical_cik["legal_name"] == "APPLE COMPUTER ACCEPTANCE INC"

    res_aapl_2000 = await api.get_json(
        "/api/v1/resolve/ticker",
        params={"ticker": "AAPL", "exchange": "XNAS", "as_of": "2000-06-01"},
    )
    assert res_aapl_2000["instrument_id"] == aapl_inst_id
    assert res_aapl_2000["legal_name"] == "APPLE COMPUTER ACCEPTANCE INC"
    assert res_aapl_2000["listed_date"] == "1994-01-26"

    res_matches = await api.get_json(
        "/api/v1/resolve/ticker/matches",
        params={"ticker": "BRK-B", "as_of": "2025-01-15"},
    )
    assert len(res_matches) == 1
    assert res_matches[0]["exchange"] == "XNYS"
    assert res_matches[0]["share_class_figi"] == "BBG001S5PQK8"

    batch_tickers = await api.post_json(
        "/api/v1/resolve/tickers/batch",
        json={
            "keys": [
                {"ticker": "AAPL", "exchange": "XNAS", "as_of_date": "2025-01-15"},
                {"ticker": "BRIT", "exchange": "XNYS", "as_of_date": "2025-01-15"},
                {"ticker": "FLBK", "exchange": "XNYS", "as_of_date": "2025-01-15"},
                {"ticker": "BRK-WT", "exchange": "XNYS", "as_of_date": "2025-01-15"},
            ]
        },
    )
    assert [r["ticker"] if r else None for r in batch_tickers["results"]] == [
        "AAPL",
        "BRIT",
        "FLBK",
        None,  # Warrant was quarantined, never inserted
    ]
    assert batch_tickers["results"][1]["security_type"] == "adr"
    assert batch_tickers["results"][1]["country"] == "GB"

    res_by_sc_figi = await api.get_json(
        "/api/v1/resolve/identifier",
        params={
            "identifier_type": "SHARE_CLASS_FIGI",
            "identifier_value": "BBG001S5N8V8",
            "as_of": "2025-01-15",
            "resolve_canonical_listing": "true",
        },
    )
    assert res_by_sc_figi["instrument_id"] == aapl_inst_id
    assert res_by_sc_figi["listing_id"] == aapl_listing_id
    assert res_by_sc_figi["ticker"] == "AAPL"

    batch_ids = await api.post_json(
        "/api/v1/resolve/identifiers/batch",
        json={
            "resolve_canonical_listing": True,
            "keys": [
                {
                    "identifier_type": "FIGI_COMPOSITE",
                    "identifier_value": "BBG000B9XRY4",
                    "as_of_date": "2025-01-15",
                },
                {
                    "identifier_type": "FIGI_EXCHANGE",
                    "identifier_value": "BBG000ZIPSEX",
                    "as_of_date": "2025-01-15",
                },
                {
                    "identifier_type": "SHARE_CLASS_FIGI",
                    "identifier_value": "BBG000FLBKSC",
                    "as_of_date": "2025-01-15",
                },
            ],
        },
    )
    assert [r["ticker"] for r in batch_ids["results"]] == ["AAPL", "ZIPS", "FLBK"]

    # --- UI Boundary Verification: Filings PIT accepted_at Cutoffs ---
    # 1 second before 2024 10-K acceptance -> excludes 2024 10-K, includes 1999 & 1994 10-Ks
    filings_before_2024 = await api.get_json(
        f"/api/v1/issuers/{aapl_issuer_id}/filings",
        params={"as_of": "2024-11-01T16:29:59Z", "filing_type": "10-K"},
    )
    assert {f["accession_number"] for f in filings_before_2024} == {
        "0000320193-99-000001",
        "0000320193-94-000001",
    }

    # Exact second of 2024 10-K acceptance -> includes all 3 core 10-K filings (Form 4 excluded)
    filings_at_2024 = await api.get_json(
        f"/api/v1/issuers/{aapl_issuer_id}/filings",
        params={"as_of": "2024-11-01T16:30:00Z"},
    )
    assert len(filings_at_2024) == 3

    # Pre-2002 missing acceptanceDateTime synthesized to 1999-12-22 23:59:59 EST = 1999-12-23T04:59:59Z
    filings_1999_midday = await api.get_json(
        f"/api/v1/issuers/{aapl_issuer_id}/filings",
        params={"as_of": "1999-12-22T20:00:00Z"},
    )
    assert [f["accession_number"] for f in filings_1999_midday] == ["0000320193-94-000001"]

    by_acc = await api.get_json("/api/v1/filings/by-accession/0000320193-24-000123")
    by_id = await api.get_json(f"/api/v1/filings/{by_acc['filing_id']}")
    assert by_id["accession_number"] == "0000320193-24-000123"

    # --- UI Boundary Verification: Survivorship-Bias-Free Universe ---
    uni_2000 = await api.get_json("/api/v1/universe", params={"as_of": "2000-06-01"})
    assert [m["ticker"] for m in uni_2000["members"]] == ["AAPL"]

    uni_2025 = await api.get_json(
        "/api/v1/universe",
        params={"as_of": "2025-01-15", "grain": "instrument", "require_active_ticker": "true"},
    )
    assert {m["ticker"] for m in uni_2025["members"]} == {
        "AAPL",
        "BRK-A",
        "BRK-B",
        "BRIT",
        "FLBK",
        "ZIPS",
    }

    uni_adr = await api.get_json(
        "/api/v1/universe",
        params={"as_of": "2025-01-15", "security_types": ["adr"], "countries": ["GB"]},
    )
    assert [m["ticker"] for m in uni_adr["members"]] == ["BRIT"]


async def test_incremental_sync_caching_fault_recovery_and_offline_replay(
    sm_env: SecurityMasterAcceptanceEnv,
) -> None:
    """Scenario 2: 429/503 retries, ETag/304 & OpenFIGI cache hits, Day-2 SCD-2/upgrade/faults, offline replay."""
    world = sm_env.world
    cik_1 = "0003000001"
    cik_2 = "0003000002"
    cik_3 = "0003000003"
    shared_acc = "0003000001-24-000001"

    world.add_company(
        CompanySpec(
            cik=cik_1,
            legal_name="Alpha Legacy Corp",
            state_of_incorporation="DE",
            recent_filings=[
                FilingSpec(
                    accession_number=shared_acc,
                    form="10-K",
                    filing_date="2024-02-15",
                    report_date="2023-12-31",
                    accepted_at="2024-02-15T16:00:00.000Z",
                )
            ],
            listings=[
                TickerListingSpec(
                    ticker="ALPH",
                    sec_exchange="NYSE",
                    openfigi_exch_code="UN",
                    openfigi_items=(
                        make_openfigi_item(
                            ticker="ALPH",
                            name="ALPHA LEGACY CORP",
                            exch_code="UN",
                            figi="BBG000ALPH01",
                            composite_figi="BBG000ALPH02",
                            share_class_figi="BBG000ALPH03",
                        ),
                    ),
                )
            ],
        )
    )
    # Company 2 starts without an OpenFIGI hit (SEC-only fallback -> upgraded on Day 2)
    world.add_company(
        CompanySpec(
            cik=cik_2,
            legal_name="Upgradeable Labs Inc",
            state_of_incorporation="CA",
            recent_filings=[
                FilingSpec(
                    accession_number="0003000002-24-000001",
                    form="10-K",
                    filing_date="2024-03-01",
                    report_date="2023-12-31",
                    accepted_at="2024-03-01T16:00:00.000Z",
                )
            ],
            listings=[
                TickerListingSpec(
                    ticker="UPGR",
                    sec_exchange="Nasdaq",
                    openfigi_items=(),  # No OpenFIGI match on Day 1
                )
            ],
        )
    )
    # Company 3 will be dropped from company_tickers_exchange on Day 2 (must NOT auto-delist)
    world.add_company(
        CompanySpec(
            cik=cik_3,
            legal_name="Persistent Equity Co",
            state_of_incorporation="NY",
            recent_filings=[
                FilingSpec(
                    accession_number="0003000003-24-000001",
                    form="10-K",
                    filing_date="2024-03-05",
                    report_date="2023-12-31",
                    accepted_at="2024-03-05T16:00:00.000Z",
                )
            ],
            listings=[
                TickerListingSpec(
                    ticker="PERS",
                    sec_exchange="NYSE",
                    openfigi_exch_code="UN",
                    openfigi_items=(
                        make_openfigi_item(
                            ticker="PERS",
                            name="PERSISTENT EQUITY CO",
                            exch_code="UN",
                            figi="BBG000PERS01",
                            composite_figi="BBG000PERS02",
                            share_class_figi="BBG000PERS03",
                        ),
                    ),
                )
            ],
        )
    )
    sm_env.sync_world()

    # Inject transient 429 & 503 faults with short Retry-After to prove real BaseHttpConnector retries
    sm_env.sec.inject_fault(
        "GET",
        f"/submissions/CIK{cik_1}\\.json",
        status=429,
        body="rate limited",
        headers={"Retry-After": "0.01"},
        times=1,
    )
    sm_env.openfigi.inject_fault(
        "POST",
        "/v3/mapping",
        status=503,
        body="temporarily unavailable",
        headers={"Retry-After": "0.01"},
        times=1,
    )

    orch = sm_env.build_reference_orchestrator()
    run1 = await orch.run_live(
        mode=IngestionMode.INCREMENTAL,
        as_of_date=date(2025, 3, 1),
        ciks=[cik_1, cik_2, cik_3],
    )
    assert run1.status == RunStatus.SUCCEEDED
    assert run1.metrics_json["issuers_created"] == 3
    assert any(r.status == 429 for r in sm_env.sec.requests)
    assert any(r.status == 503 for r in sm_env.openfigi.requests)

    # --- Unchanged Incremental Re-Run: 304 Not Modified + 0 OpenFIGI HTTP calls ---
    sm_env.sec.clear_requests()
    sm_env.openfigi.clear_requests()
    run2 = await orch.run_live(
        mode=IngestionMode.INCREMENTAL,
        as_of_date=date(2025, 3, 2),
        ciks=[cik_1, cik_2, cik_3],
    )
    assert run2.status == RunStatus.SUCCEEDED
    assert run2.metrics_json["issuers_skipped_unchanged"] == 3
    assert run2.metrics_json["openfigi_api_requests"] == 0
    assert run2.metrics_json["openfigi_cache_hits"] == 3
    assert all(r.status == 304 for r in sm_env.sec.requests)
    sm_env.openfigi.assert_no_requests()

    # --- Day 2 World Evolution: rename + new 10-Q, OpenFIGI upgrade, absence, co-registrant, corrupt ---
    world.rename_company(
        cik_1,
        "Alpha Global Holdings",
        previous_from="2024-02-15",
        previous_to="2025-03-10",
    )
    world.add_filing(
        cik_1,
        FilingSpec(
            accession_number="0003000001-25-000010",
            form="10-Q",
            filing_date="2025-03-10",
            report_date="2024-12-31",
            accepted_at="2025-03-10T15:30:00.000Z",
        ),
    )

    # Upgrade Company 2 with OpenFIGI enrichment (TTL=0 forces refresh for the upgraded cache entry)
    world.register_openfigi_items(
        "UPGR",
        [
            make_openfigi_item(
                ticker="UPGR",
                name="UPGRADEABLE LABS INC",
                exch_code="UW",
                figi="BBG000UPGREX",
                composite_figi="BBG000UPGRCM",
                share_class_figi="BBG000UPGRSC",
            )
        ],
    )

    # Drop Company 3 from company_tickers_exchange snapshot
    world.remove_from_company_tickers(cik_3)

    # Company 4 has co-registrant duplicate accession (owned by cik_1) + its own valid 10-K
    cik_4 = "0003000004"
    world.add_company(
        CompanySpec(
            cik=cik_4,
            legal_name="CoRegistrant Partner LLC",
            state_of_incorporation="DE",
            recent_filings=[
                FilingSpec(
                    accession_number=shared_acc,  # collides with cik_1 -> FILING_IMMUTABLE_MISMATCH
                    form="10-K",
                    filing_date="2024-02-15",
                    report_date="2023-12-31",
                    accepted_at="2024-02-15T16:00:00.000Z",
                ),
                FilingSpec(
                    accession_number="0003000004-25-000002",
                    form="10-K",
                    filing_date="2025-03-09",
                    report_date="2024-12-31",
                    accepted_at="2025-03-09T18:00:00.000Z",
                ),
            ],
            listings=[
                TickerListingSpec(
                    ticker="CORG",
                    sec_exchange="NYSE",
                    openfigi_exch_code="UN",
                    openfigi_items=(
                        make_openfigi_item(
                            ticker="CORG",
                            name="COREGISTRANT PARTNER LLC",
                            exch_code="UN",
                            figi="BBG000CORGEX",
                            composite_figi="BBG000CORGCM",
                            share_class_figi="BBG000CORGSC",
                        ),
                    ),
                )
            ],
        )
    )

    # Company 5 returns corrupt JSON -> fault isolated per issuer
    cik_corrupt = "0003000005"
    world.add_company(
        CompanySpec(
            cik=cik_corrupt,
            legal_name="Corrupt Feed Corp",
            listings=[TickerListingSpec(ticker="CRPT", sec_exchange="NYSE")],
        )
    )
    world.set_raw_submissions_override(cik_corrupt, b"{not-valid-json")
    sm_env.sync_world()

    orch_refresh = sm_env.build_reference_orchestrator(openfigi_cache_ttl_days=0)
    run3 = await orch_refresh.run_live(
        mode=IngestionMode.INCREMENTAL,
        as_of_date=date(2025, 3, 10),
    )
    assert run3.status == RunStatus.PARTIAL_SUCCESS
    assert run3.metrics_json["issuers_failed"] == 1
    assert run3.metrics_json["filings_immutable_mismatches"] == 1
    assert run3.metrics_json["snapshot_absence_candidates"] == 1

    api = sm_env.api

    # Verify SCD-2 legal name transition on cik_1 via UI endpoints
    c1_before = await api.get_json(f"/api/v1/resolve/issuer/cik/{cik_1}", params={"as_of": "2025-03-09"})
    c1_after = await api.get_json(f"/api/v1/resolve/issuer/cik/{cik_1}", params={"as_of": "2025-03-10"})
    assert c1_before["legal_name"] == "Alpha Legacy Corp"
    assert c1_after["legal_name"] == "Alpha Global Holdings"

    # Verify new 10-Q respects accepted_at cutoff
    c1_id = c1_after["issuer_id"]
    assert len(await api.get_json(f"/api/v1/issuers/{c1_id}/filings", params={"as_of": "2025-03-10T15:29:59Z"})) == 1
    assert len(await api.get_json(f"/api/v1/issuers/{c1_id}/filings", params={"as_of": "2025-03-10T15:30:00Z"})) == 2

    # Verify co-registrant collision preserved cik_1's ownership of shared_acc
    shared_filing = await api.get_json(f"/api/v1/filings/by-accession/{shared_acc}")
    assert shared_filing["issuer_id"] == c1_id

    # Verify Company 2 upgraded in-place to OpenFIGI identifiers (same instrument, no duplicates)
    upgr_res = await api.get_json(
        "/api/v1/resolve/identifier",
        params={
            "identifier_type": "SHARE_CLASS_FIGI",
            "identifier_value": "BBG000UPGRSC",
            "as_of": "2025-03-10",
            "resolve_canonical_listing": "true",
        },
    )
    assert upgr_res["ticker"] == "UPGR"
    assert upgr_res["exchange"] == "XNAS"

    # Verify Company 3 (absent from FULL snapshot) was NOT auto-delisted
    c3_res = await api.get_json(
        "/api/v1/resolve/ticker",
        params={"ticker": "PERS", "exchange": "XNYS", "as_of": "2025-03-10"},
    )
    c3_issuer = await api.get_json(f"/api/v1/issuers/{c3_res['issuer_id']}")
    assert c3_issuer["status"] == "active"

    # Verify corrupt CIK 5 was never created
    corrupt_resp = await api.get(f"/api/v1/resolve/issuer/cik/{cik_corrupt}", params={"as_of": "2025-03-10"})
    api.assert_problem(corrupt_resp, status=404, code="entity_not_found")

    # --- Offline Deterministic Replay from Relocated Raw Store (ZERO external HTTP calls) ---
    relocated_dir, relocated_store = sm_env.clone_raw_store("relocated_offline_store")
    sm_env.sec.clear_requests()
    sm_env.openfigi.clear_requests()

    replay_orch = sm_env.build_reference_orchestrator(
        raw_store=relocated_store,
        ingestion_raw_store_dir=relocated_dir,
    )
    run_replay = await replay_orch.run_replay(
        as_of_date=date(2025, 3, 10),
        ciks=[cik_1, cik_2, cik_3, cik_4],
        force_reprocess=True,
    )
    assert run_replay.status == RunStatus.SUCCEEDED
    assert run_replay.metrics_json["issuers_seen"] == 4
    assert run_replay.metrics_json["filings_immutable_mismatches"] == 1
    assert run_replay.metrics_json["openfigi_api_requests"] == 0
    assert run_replay.metrics_json["openfigi_cache_hits"] >= 3
    sm_env.sec.assert_no_requests()
    sm_env.openfigi.assert_no_requests()


async def test_corporate_actions_full_lifecycle_and_reference_sync_coexistence(
    sm_env: SecurityMasterAcceptanceEnv,
) -> None:
    """Scenario 3: Ingested universe -> full multi-year corporate actions -> post-M&A SEC sync guardrail -> UI API."""
    world = sm_env.world
    d0 = "2018-01-02"

    # Seed 8 realistic companies exclusively through fake SEC EDGAR + OpenFIGI ingestion!
    seed_companies = [
        ("0004000001", "Legacy Social Inc.", "Nasdaq", "FB", "UW", "BBG400FB001", "BBG400FB002", "BBG400FB003"),
        ("0004000002", "Industrial Holdings", "NYSE", "INDH", "UN", "BBG400IN001", "BBG400IN002", "BBG400IN003"),
        ("0004000003", "Target Alpha Corp", "Nasdaq", "TGTA", "UW", "BBG400TA001", "BBG400TA002", "BBG400TA003"),
        ("0004000004", "Acquirer Beta Corp", "NYSE", "ACQB", "UN", "BBG400AB001", "BBG400AB002", "BBG400AB003"),
        ("0004000005", "CashOut Gamma LLC", "Nasdaq", "CSHG", "UW", "BBG400CG001", "BBG400CG002", "BBG400CG003"),
        ("0004000006", "Distressed Delta Inc", "NYSE", "DSTD", "UN", "BBG400DD001", "BBG400DD002", "BBG400DD003"),
        ("0004000007", "MegaCorp Global", "NYSE", "MEGA", "UN", "BBG400MG001", "BBG400MG002", "BBG400MG003"),
        ("0004000008", "Reuser Tech Corp", "Nasdaq", "REUS", "UW", "BBG400RU001", "BBG400RU002", "BBG400RU003"),
        ("0004000009", "DualVenue Equity Inc", "NYSE", "DUAL", "UN", "BBG400DV001", "BBG400DV002", "BBG400DV003"),
    ]
    for cik, name, sec_ex, ticker, exch_code, figi, comp_figi, sc_figi in seed_companies:
        listings = [
            TickerListingSpec(
                ticker=ticker,
                sec_exchange=sec_ex,
                openfigi_exch_code=exch_code if sec_ex == "NYSE" else None,
                openfigi_items=(
                    make_openfigi_item(
                        ticker=ticker,
                        name=name.upper(),
                        exch_code=exch_code,
                        figi=figi,
                        composite_figi=comp_figi,
                        share_class_figi=sc_figi,
                    ),
                ),
            )
        ]
        # Acquirer Beta also has a Class B share ingested directly from SEC + OpenFIGI
        if cik == "0004000004":
            listings.append(
                TickerListingSpec(
                    ticker="ACQB-B",
                    sec_exchange="NYSE",
                    openfigi_exch_code="UN",
                    openfigi_items=(
                        make_openfigi_item(
                            ticker="ACQB/B",
                            name="ACQUIRER BETA CORP-CL B",
                            exch_code="UN",
                            figi="BBG400ABB01",
                            composite_figi="BBG400ABB02",
                            share_class_figi="BBG400ABB03",
                        ),
                    ),
                )
            )
        world.add_company(
            CompanySpec(
                cik=cik,
                legal_name=name,
                state_of_incorporation="DE",
                recent_filings=[
                    FilingSpec(
                        accession_number=f"{cik}-18-000001",
                        form="10-K",
                        filing_date=d0,
                        report_date="2017-12-31",
                        accepted_at="2018-01-02T16:00:00.000Z",
                    )
                ],
                listings=listings,
            )
        )
    sm_env.sync_world()

    ref_orch = sm_env.build_reference_orchestrator()
    boot = await ref_orch.run_live(
        mode=IngestionMode.BOOTSTRAP,
        as_of_date=date(2019, 1, 15),
        ciks=[c[0] for c in seed_companies],
    )
    assert boot.status == RunStatus.SUCCEEDED
    assert boot.metrics_json["issuers_created"] == 9
    assert boot.metrics_json["instruments_created"] == 10  # includes ACQB-B

    api = sm_env.api

    async def _resolve(ticker: str, exchange: str) -> dict[str, object]:
        return await api.get_json(
            "/api/v1/resolve/ticker",
            params={"ticker": ticker, "exchange": exchange, "as_of": "2019-06-01"},
        )

    fb = await _resolve("FB", "XNAS")
    ind = await _resolve("INDH", "XNYS")
    tgta = await _resolve("TGTA", "XNAS")
    acqb = await _resolve("ACQB", "XNYS")
    acqb_b = await _resolve("ACQB-B", "XNYS")
    cshg = await _resolve("CSHG", "XNAS")
    dstd = await _resolve("DSTD", "XNYS")
    mega = await _resolve("MEGA", "XNYS")
    reus = await _resolve("REUS", "XNAS")
    dual = await _resolve("DUAL", "XNYS")

    # Enrich CUSIP / ISIN / SEDOL + secondary XNAS listing on DualVenue through the UI API
    await api.post_json(
        f"/api/v1/instruments/{fb['instrument_id']}/identifiers",
        expected_status=201,
        json={"identifier_type": "CUSIP", "identifier_value": "30303M102", "valid_from": d0},
    )
    await api.post_json(
        f"/api/v1/instruments/{fb['instrument_id']}/identifiers",
        expected_status=201,
        json={"identifier_type": "ISIN", "identifier_value": "US30303M1027", "valid_from": d0},
    )
    await api.post_json(
        f"/api/v1/listings/{fb['listing_id']}/identifiers",
        expected_status=201,
        json={"identifier_type": "SEDOL", "identifier_value": "B7TL820", "valid_from": d0},
    )
    await api.post_json(
        f"/api/v1/instruments/{tgta['instrument_id']}/identifiers",
        expected_status=201,
        json={"identifier_type": "CUSIP", "identifier_value": "88888A101", "valid_from": d0},
    )
    await api.post_json(
        f"/api/v1/instruments/{dual['instrument_id']}/identifiers",
        expected_status=201,
        json={"identifier_type": "CUSIP", "identifier_value": "22222D109", "valid_from": d0},
    )
    dual_nasdaq = await api.post_json(
        f"/api/v1/instruments/{dual['instrument_id']}/listings/with-ticker",
        expected_status=201,
        json={
            "exchange": "XNAS",
            "currency": "USD",
            "is_primary": False,
            "listed_date": "2019-01-02",
            "ticker": "DUALQ",
        },
    )
    dual_nasdaq_listing_id = dual_nasdaq["listing"]["listing_id"]

    # --- 1. Ingest out-of-order multi-year NDJSON corporate action bundle via apply_file ---
    ndjson_events = [
        # 2024-02-01: 2nd-hop merger Acquirer Beta -> MegaCorp (0.5x)
        {
            "action_type": "merger",
            "source": "ca_feed",
            "external_event_id": "evt-09-hop2-merger",
            "effective_date": "2024-02-01",
            "predecessor": {"instrument_id": acqb["instrument_id"]},
            "successor": {"instrument_id": mega["instrument_id"]},
            "ratio": "0.5",
        },
        # 2023-10-01: Class B conversion into Class A
        {
            "action_type": "conversion",
            "source": "ca_feed",
            "external_event_id": "evt-08-classb-conv",
            "effective_date": "2023-10-01",
            "predecessor": {"instrument_id": acqb_b["instrument_id"]},
            "successor": {"instrument_id": acqb["instrument_id"]},
            "ratio": "1",
            "terminates_predecessor": True,
            "promote_successor_primary": True,
        },
        # 2023-06-15: Cash-out acquisition + Bankruptcy (NULL successors)
        {
            "action_type": "acquisition",
            "source": "ca_feed",
            "external_event_id": "evt-06-cashout",
            "effective_date": "2023-06-15",
            "predecessor": {"instrument_id": cshg["instrument_id"]},
            "successor": None,
            "notes": "Cash buyout",
        },
        {
            "action_type": "bankruptcy",
            "source": "ca_feed",
            "external_event_id": "evt-07-bankruptcy",
            "effective_date": "2023-06-15",
            "predecessor": {"instrument_id": dstd["instrument_id"]},
            "successor": None,
            "notes": "Chapter 7 liquidation",
        },
        # 2022-11-14: Same-day circular ticker swap on XNAS: META <-> TGTA
        {
            "action_type": "ticker_change",
            "source": "ca_feed",
            "external_event_id": "evt-05b-swap-reuser",
            "effective_date": "2022-11-14",
            "listing": {"exchange": "XNAS", "ticker": "TGTA"},
            "new_ticker": "META",
        },
        {
            "action_type": "ticker_change",
            "source": "ca_feed",
            "external_event_id": "evt-05a-swap-tech",
            "effective_date": "2022-11-14",
            "listing": {"exchange": "XNAS", "ticker": "META"},
            "new_ticker": "TGTA",
        },
        # 2022-04-01: Same-day ticker reuse (submitted BEFORE merger to prove planner ordering!)
        {
            "action_type": "ticker_change",
            "source": "ca_feed",
            "external_event_id": "evt-04b-reuse-tgta",
            "effective_date": "2022-04-01",
            "listing": {"exchange": "XNAS", "ticker": "REUS"},
            "new_ticker": "TGTA",
        },
        {
            "action_type": "merger",
            "source": "ca_feed",
            "external_event_id": "evt-04a-merger-alpha-beta",
            "effective_date": "2022-04-01",
            "predecessor": {"identifier_type": "CUSIP", "identifier_value": "88888A101"},
            "successor": {"instrument_id": acqb["instrument_id"]},
            "ratio": "0.75",
        },
        # 2021-09-01: Exchange transfer XNYS -> XNAS preserving instrument_id
        {
            "action_type": "exchange_transfer",
            "source": "ca_feed",
            "external_event_id": "evt-03-exchange-transfer",
            "effective_date": "2021-09-01",
            "listing": {"exchange": "XNYS", "ticker": "INDH"},
            "new_exchange": "XNAS",
        },
        # 2021-05-03: Spin-off creating new child issuer/instrument/listing (0.25x)
        {
            "action_type": "spinoff",
            "source": "ca_feed",
            "external_event_id": "evt-02-spinoff",
            "effective_date": "2021-05-03",
            "parent": {"instrument_id": ind["instrument_id"]},
            "child_spec": {
                "new_issuer": {
                    "legal_name": "SpunSub Manufacturing",
                    "cik": "0004999001",
                    "country": "US",
                },
                "security_identifiers": [
                    {"identifier_type": "CUSIP", "identifier_value": "77777S105"}
                ],
                "listings": [
                    {
                        "exchange": "XNYS",
                        "currency": "USD",
                        "ticker": "SPUN",
                        "is_primary": True,
                    }
                ],
            },
            "ratio": "0.25",
        },
        # 2020-03-16: Rename + ticker change + CUSIP/ISIN/SEDOL rollover
        {
            "action_type": "identifier_change",
            "source": "ca_feed",
            "external_event_id": "evt-01c-fb-ids",
            "effective_date": "2020-03-16",
            "instrument": {"identifier_type": "CUSIP", "identifier_value": "30303M102"},
            "listing": {"listing_id": fb["listing_id"]},
            "security_identifiers": [
                {"identifier_type": "CUSIP", "new_value": "30303M999"},
                {"identifier_type": "ISIN", "new_value": "US30303M9999"},
            ],
            "listing_identifiers": [
                {"identifier_type": "SEDOL", "new_value": "B999999"},
            ],
        },
        {
            "action_type": "ticker_change",
            "source": "ca_feed",
            "external_event_id": "evt-01b-fb-ticker",
            "effective_date": "2020-03-16",
            "listing": {"exchange": "XNAS", "ticker": "FB"},
            "new_ticker": "META",
        },
        {
            "action_type": "issuer_rename",
            "source": "ca_feed",
            "external_event_id": "evt-01a-fb-rename",
            "effective_date": "2020-03-16",
            "issuer": {"cik": "0004000001"},
            "legal_name": "Meta Platforms Acceptance",
        },
        # 2024-02-01: Explicit primary_update on MegaCorp
        {
            "action_type": "primary_update",
            "source": "ca_feed",
            "external_event_id": "evt-10-mega-primary",
            "effective_date": "2024-02-01",
            "instrument": {"instrument_id": mega["instrument_id"]},
        },
    ]
    ndjson_file = sm_env.write_drop_file(
        "historical_actions.ndjson",
        serialize_corporate_actions(ndjson_events, fmt="ndjson"),
    )

    ca_orch = sm_env.build_ca_orchestrator()
    file_summary = await ca_orch.apply_file(ndjson_file)
    assert file_summary.status == RunStatus.SUCCEEDED
    assert file_summary.metrics["events_applied"] == len(ndjson_events) - 1
    assert file_summary.metrics["events_skipped_noop"] == 1  # mega was already primary
    assert file_summary.metrics["swap_groups_applied"] == 1
    assert file_summary.metrics["lineage_edges_created"] == 6

    # CSV file drop for DualVenue partial + final delisting cascade
    csv_events = [
        {
            "action_type": "delisting",
            "source": "ca_csv",
            "external_event_id": "dual-delist-nyse",
            "effective_date": "2021-01-15",
            "listing": {"listing_id": dual["listing_id"]},
            "reason": "voluntary",
        },
        {
            "action_type": "delisting",
            "source": "ca_csv",
            "external_event_id": "dual-delist-nasdaq",
            "effective_date": "2023-08-01",
            "listing": {"listing_id": dual_nasdaq_listing_id},
            "reason": "non_compliance",
        },
    ]
    csv_file = sm_env.write_drop_file(
        "dual_delistings.csv",
        serialize_corporate_actions(csv_events, fmt="csv"),
    )
    csv_summary = await ca_orch.apply_file(csv_file)
    assert csv_summary.status == RunStatus.SUCCEEDED
    assert csv_summary.metrics["events_applied"] == 2

    # --- 2. Live API Corporate Action Maintenance: dry_run, splice, idempotency, drift 409, causal barrier ---
    splice_event = {
        "action_type": "identifier_change",
        "source": "ui_ops",
        "external_event_id": "fb-cusip-splice-2019",
        "effective_date": "2019-07-01",
        "instrument": {"instrument_id": fb["instrument_id"]},
        "security_identifiers": [
            {"identifier_type": "CUSIP", "new_value": "30303M555"},
        ],
    }
    # Without allow_historical_splice -> 409 temporal_validation_error
    splice_denied = await api.post(
        "/api/v1/corporate-actions/apply",
        json={"event": splice_event, "allow_historical_splice": False},
    )
    api.assert_problem(splice_denied, status=409, code="temporal_validation_error")

    # Dry-run with allow_historical_splice=True does not persist
    splice_dry = await api.post_json(
        "/api/v1/corporate-actions/apply",
        json={"event": splice_event, "allow_historical_splice": True, "dry_run": True},
    )
    assert splice_dry["dry_run"] is True
    assert splice_dry["changed"] is True
    assert (
        await api.get(
            "/api/v1/resolve/identifier",
            params={"identifier_type": "CUSIP", "identifier_value": "30303M555", "as_of": "2019-08-01"},
        )
    ).status_code == 404

    # Live apply splice succeeds
    splice_applied = await api.post_json(
        "/api/v1/corporate-actions/apply",
        json={"event": splice_event, "allow_historical_splice": True},
    )
    assert splice_applied["status"] == "applied"
    splice_event_id = splice_applied["event_id"]

    # Re-apply exact same event -> skipped_noop
    splice_noop = await api.post_json(
        "/api/v1/corporate-actions/apply",
        json={"event": splice_event, "allow_historical_splice": True},
    )
    assert splice_noop["status"] == "skipped_noop"
    assert splice_noop["changed"] is False

    # Payload drift on same (source, external_event_id) -> 409 duplicate_entity
    drifted_event = {
        **splice_event,
        "security_identifiers": [{"identifier_type": "CUSIP", "new_value": "30303M777"}],
    }
    drift_resp = await api.post(
        "/api/v1/corporate-actions/apply",
        json={"event": drifted_event, "allow_historical_splice": True},
    )
    api.assert_problem(drift_resp, status=409, code="duplicate_entity")

    # Causal barrier via POST /api/v1/corporate-actions/replay
    cb_summary = await api.post_json(
        "/api/v1/corporate-actions/replay",
        json={
            "events": [
                {
                    "action_type": "ticker_change",
                    "source": "ui_cb",
                    "external_event_id": "cb-ooo-fail",
                    "effective_date": "2020-01-01",  # out-of-order on fb listing -> fails
                    "listing": {"listing_id": fb["listing_id"]},
                    "new_ticker": "BADT",
                },
                {
                    "action_type": "status_update",
                    "source": "ui_cb",
                    "external_event_id": "cb-blocked-status",
                    "effective_date": "2024-05-01",
                    "listing": {"listing_id": fb["listing_id"]},
                    "listing_status": "suspended",
                },
            ]
        },
    )
    assert cb_summary["status"] == "partial_success"
    assert cb_summary["metrics"]["events_quarantined"] == 1
    assert cb_summary["metrics"]["events_causal_blocked"] == 1
    assert cb_summary["outcomes"][1]["error_code"] == "UPSTREAM_CAUSAL_FAILURE"

    # --- 3. Story 5 + Story 6 Coexistence Guardrail: SEC Sync after M&A/Bankruptcy ---
    # Add trailing Form 15 / 8-K filings for merged Target Alpha & bankrupt Distressed Delta
    world.add_filing(
        "0004000003",
        FilingSpec(
            accession_number="0004000003-22-000099",
            form="15-12B",
            filing_date="2022-04-12",
            accepted_at="2022-04-12T20:00:00.000Z",
        ),
    )
    world.add_filing(
        "0004000006",
        FilingSpec(
            accession_number="0004000006-23-000099",
            form="8-K",
            filing_date="2023-07-05",
            accepted_at="2023-07-05T19:00:00.000Z",
        ),
    )
    sm_env.sync_world()

    post_ma_sync = await ref_orch.run_live(
        mode=IngestionMode.INCREMENTAL,
        as_of_date=date(2024, 6, 1),
        ciks=["0004000003", "0004000006"],
    )
    assert post_ma_sync.status == RunStatus.SUCCEEDED
    assert post_ma_sync.metrics_json["filings_inserted"] == 2

    # Merged/bankrupt entities MUST remain terminal (not resurrected) while trailing filings exist!
    tgta_issuer = await api.get_json(f"/api/v1/issuers/{tgta['issuer_id']}")
    dstd_issuer = await api.get_json(f"/api/v1/issuers/{dstd['issuer_id']}")
    tgta_listing = await api.get_json(f"/api/v1/listings/{tgta['listing_id']}")
    assert tgta_issuer["status"] == "merged"
    assert dstd_issuer["status"] == "bankrupt"
    assert tgta_listing["status"] == "delisted"

    tgta_filings = await api.get_json(f"/api/v1/issuers/{tgta['issuer_id']}/filings")
    assert "0004000003-22-000099" in {f["accession_number"] for f in tgta_filings}
    dstd_filings = await api.get_json(f"/api/v1/issuers/{dstd['issuer_id']}/filings")
    assert "0004000006-23-000099" in {f["accession_number"] for f in dstd_filings}

    # --- 4. Comprehensive PIT Verification across All UI Read Endpoints ---
    # 3-segment spliced CUSIP intervals on FB/Meta:
    # [2018-01-02, 2019-07-01) -> 30303M102; [2019-07-01, 2020-03-16) -> 30303M555; [2020-03-16, NULL) -> 30303M999
    for cusip_val, check_date in (
        ("30303M102", "2019-06-30"),
        ("30303M555", "2019-07-01"),
        ("30303M555", "2020-03-15"),
        ("30303M999", "2020-03-16"),
    ):
        r_cusip = await api.get_json(
            "/api/v1/resolve/identifier",
            params={"identifier_type": "CUSIP", "identifier_value": cusip_val, "as_of": check_date},
        )
        assert r_cusip["instrument_id"] == fb["instrument_id"]

    # SEDOL & ISIN rollover
    assert (
        await api.get_json(
            "/api/v1/resolve/identifier",
            params={"identifier_type": "SEDOL", "identifier_value": "B999999", "as_of": "2020-03-16"},
        )
    )["listing_id"] == fb["listing_id"]
    assert (
        await api.get_json(
            "/api/v1/resolve/identifier",
            params={"identifier_type": "ISIN", "identifier_value": "US30303M9999", "as_of": "2020-03-16"},
        )
    )["instrument_id"] == fb["instrument_id"]

    # Exchange transfer (INDH moves XNYS -> XNAS on 2021-09-01, same instrument_id)
    ind_pre = await api.get_json("/api/v1/resolve/ticker", params={"ticker": "INDH", "exchange": "XNYS", "as_of": "2021-08-31"})
    ind_post = await api.get_json("/api/v1/resolve/ticker", params={"ticker": "INDH", "exchange": "XNAS", "as_of": "2021-09-01"})
    assert ind_pre["instrument_id"] == ind["instrument_id"] == ind_post["instrument_id"]
    assert (await api.get("/api/v1/resolve/ticker", params={"ticker": "INDH", "exchange": "XNYS", "as_of": "2021-09-01"})).status_code == 404

    # Same-day ticker reuse (2022-04-01) & circular ticker swap (2022-11-14)
    assert (await api.get_json("/api/v1/resolve/ticker", params={"ticker": "TGTA", "exchange": "XNAS", "as_of": "2022-03-31"}))["instrument_id"] == tgta["instrument_id"]
    assert (await api.get_json("/api/v1/resolve/ticker", params={"ticker": "TGTA", "exchange": "XNAS", "as_of": "2022-04-01"}))["instrument_id"] == reus["instrument_id"]
    assert (await api.get_json("/api/v1/resolve/ticker", params={"ticker": "TGTA", "exchange": "XNAS", "as_of": "2022-11-14"}))["instrument_id"] == fb["instrument_id"]
    assert (await api.get_json("/api/v1/resolve/ticker", params={"ticker": "META", "exchange": "XNAS", "as_of": "2022-11-14"}))["instrument_id"] == reus["instrument_id"]

    # DualVenue cascade: instrument delisted, issuer inactive, CUSIP closed on 2023-08-01,
    # issuer_history kept open (ADR-1) so trailing CIK lookup still works!
    assert (await api.get_json(f"/api/v1/instruments/{dual['instrument_id']}"))["status"] == "delisted"
    assert (await api.get_json(f"/api/v1/issuers/{dual['issuer_id']}"))["status"] == "inactive"
    assert (await api.get("/api/v1/resolve/identifier", params={"identifier_type": "CUSIP", "identifier_value": "22222D109", "as_of": "2023-08-01"})).status_code == 404
    assert (await api.get_json("/api/v1/resolve/issuer/cik/0004000009", params={"as_of": "2024-06-01"}))["issuer_id"] == dual["issuer_id"]

    # Lineage endpoints: 2-hop merger (0.75 * 0.5 = 0.375), spin-off (0.25), liquidated cash-out/bankruptcy
    eff_hop2 = await api.get_json(
        f"/api/v1/instruments/{tgta['instrument_id']}/lineage/effective",
        params={"as_of": "2024-06-01"},
    )
    assert len(eff_hop2) == 1
    assert eff_hop2[0]["instrument_id"] == mega["instrument_id"]
    assert eff_hop2[0]["cumulative_ratio"] == "0.375"

    graph_tgta = await api.get_json(
        f"/api/v1/instruments/{tgta['instrument_id']}/lineage/graph",
        params={"direction": "forward", "as_of": "2024-06-01"},
    )
    assert len(graph_tgta["edges"]) == 2

    paths_tgta = await api.get_json(
        f"/api/v1/instruments/{tgta['instrument_id']}/lineage/paths",
        params={"direction": "forward", "as_of": "2024-06-01"},
    )
    assert len(paths_tgta) == 1
    assert paths_tgta[0]["cumulative_ratio"] == "0.375"

    succ_edges = await api.get_json(
        f"/api/v1/instruments/{tgta['instrument_id']}/lineage/successors",
        params={"as_of": "2024-06-01"},
    )
    assert len(succ_edges) == 1
    pred_edges = await api.get_json(
        f"/api/v1/instruments/{mega['instrument_id']}/lineage/predecessors",
        params={"as_of": "2024-06-01"},
    )
    assert len(pred_edges) == 1

    eff_spin = await api.get_json(
        f"/api/v1/instruments/{ind['instrument_id']}/lineage/effective",
        params={"as_of": "2024-06-01"},
    )
    spun_resolved = await api.get_json(
        "/api/v1/resolve/identifier",
        params={"identifier_type": "CUSIP", "identifier_value": "77777S105", "as_of": "2024-06-01"},
    )
    assert {o["instrument_id"]: o["cumulative_ratio"] for o in eff_spin} == {
        ind["instrument_id"]: "1",
        spun_resolved["instrument_id"]: "0.25",
    }

    eff_cash = await api.get_json(
        f"/api/v1/instruments/{cshg['instrument_id']}/lineage/effective",
        params={"as_of": "2024-06-01"},
    )
    assert eff_cash[0]["is_liquidated"] is True and eff_cash[0]["instrument_id"] is None

    eff_bk = await api.get_json(
        f"/api/v1/instruments/{dstd['instrument_id']}/lineage/effective",
        params={"as_of": "2024-06-01"},
    )
    assert eff_bk[0]["is_liquidated"] is True and eff_bk[0]["instrument_id"] is None

    # Universe snapshots, range (zero look-ahead bias!), and diff
    uni_2019 = await api.get_json("/api/v1/universe", params={"as_of": "2019-06-01", "grain": "instrument"})
    assert len(uni_2019["members"]) == 10

    uni_2024 = await api.get_json("/api/v1/universe", params={"as_of": "2024-06-01", "grain": "instrument"})
    assert {m["instrument_id"] for m in uni_2024["members"]} == {
        fb["instrument_id"],
        ind["instrument_id"],
        spun_resolved["instrument_id"],
        mega["instrument_id"],
        reus["instrument_id"],
    }

    range_2022 = await api.get_json(
        "/api/v1/universe/range",
        params={"start_date": "2022-01-01", "end_date": "2022-12-31", "grain": "listing"},
    )
    dstd_range_row = next(r for r in range_2022 if r["instrument_id"] == dstd["instrument_id"])
    assert dstd_range_row["delisted_date"] is None
    assert dstd_range_row["delisting_reason"] is None

    diff = await api.get_json(
        "/api/v1/universe/diff",
        params={"from_date": "2022-03-31", "to_date": "2023-08-15", "grain": "listing"},
    )
    exit_reasons = {r["member"]["instrument_id"]: r["delisting_reason"] for r in diff["removed"]}
    assert exit_reasons[tgta["instrument_id"]] == "merger"
    assert exit_reasons[cshg["instrument_id"]] == "merger"
    assert exit_reasons[dstd["instrument_id"]] == "bankruptcy"
    assert exit_reasons[dual["instrument_id"]] == "non_compliance"

    # Corporate action ledger API endpoints
    ledger_event = await api.get_json(f"/api/v1/corporate-actions/events/{splice_event_id}")
    assert ledger_event["external_event_id"] == "fb-cusip-splice-2019"
    fb_ledger_events = await api.get_json(
        "/api/v1/corporate-actions/events",
        params={"entity_type": "instrument", "entity_id": fb["instrument_id"]},
    )
    assert len(fb_ledger_events) >= 4

    # --- 5. Offline Corporate Actions Replay from Raw Store -> 100% Idempotent No-Op ---
    ca_replay = await ca_orch.replay_from_raw_store()
    assert ca_replay.status == RunStatus.SUCCEEDED
    assert ca_replay.metrics["events_applied"] == 0
    assert ca_replay.metrics["events_skipped_noop"] == len(ndjson_events) + len(csv_events)


async def test_cli_entrypoint_ui_curation_and_rfc9457_error_contracts(
    sm_env: SecurityMasterAcceptanceEnv,
) -> None:
    """Scenario 4: Real CLI subprocesses -> UI curation endpoints -> RFC 9457 error boundary."""
    world = sm_env.world
    cik = "0005000001"
    world.add_company(
        CompanySpec(
            cik=cik,
            legal_name="CliEndToEnd Corp",
            state_of_incorporation="DE",
            recent_filings=[
                FilingSpec(
                    accession_number="0005000001-24-000001",
                    form="10-K",
                    filing_date="2024-02-20",
                    report_date="2023-12-31",
                    accepted_at="2024-02-20T16:00:00.000Z",
                )
            ],
            listings=[
                TickerListingSpec(
                    ticker="CLIE",
                    sec_exchange="NYSE",
                    openfigi_exch_code="UN",
                    openfigi_items=(
                        make_openfigi_item(
                            ticker="CLIE",
                            name="CLIENDTOEND CORP",
                            exch_code="UN",
                            figi="BBG500CLIE01",
                            composite_figi="BBG500CLIE02",
                            share_class_figi="BBG500CLIE03",
                        ),
                    ),
                )
            ],
        )
    )
    sm_env.sync_world()

    # 1. Execute real standalone CLI subprocess commands against isolated DB & fake HTTP servers
    boot_res = (
        await sm_env.run_cli("bootstrap", "--ciks", cik, "--as-of", "2025-01-15")
    ).assert_ok()
    assert boot_res.json()["status"] == "succeeded"
    assert boot_res.json()["metrics_json"]["issuers_created"] == 1

    sync_res = (
        await sm_env.run_cli("sync", "--ciks", cik, "--as-of", "2025-01-16")
    ).assert_ok()
    assert sync_res.json()["metrics_json"]["issuers_skipped_unchanged"] == 1

    replay_res = (
        await sm_env.run_cli("replay", "--ciks", cik, "--as-of", "2025-01-16", "--force-reprocess")
    ).assert_ok()
    assert replay_res.json()["status"] == "succeeded"

    status_res = (await sm_env.run_cli("status", "--limit", "5")).assert_ok()
    assert len(status_res.json()) == 3

    # Apply a JSON corporate action bundle via CLI `ca apply`, then `ca replay` and `ca status`
    ca_json_file = sm_env.write_drop_file(
        "cli_actions.json",
        serialize_corporate_actions(
            [
                {
                    "action_type": "ticker_change",
                    "source": "cli_ca",
                    "external_event_id": "cli-tc-01",
                    "effective_date": "2025-02-01",
                    "listing": {"exchange": "XNYS", "ticker": "CLIE"},
                    "new_ticker": "CLIX",
                }
            ],
            fmt="json",
        ),
    )
    ca_apply_res = (await sm_env.run_cli("ca", "apply", "--file", str(ca_json_file))).assert_ok()
    assert ca_apply_res.json()["metrics"]["events_applied"] == 1

    ca_replay_res = (await sm_env.run_cli("ca", "replay")).assert_ok()
    assert ca_replay_res.json()["metrics"]["events_skipped_noop"] == 1

    ca_status_res = (await sm_env.run_cli("ca", "status", "--limit", "10")).assert_ok()
    assert len(ca_status_res.json()["events"]) == 1

    # 2. Verify CLI-ingested & corporate-action-updated records through the UI FastAPI boundary
    api = sm_env.api
    resolved_after_cli = await api.get_json(
        "/api/v1/resolve/ticker",
        params={"ticker": "CLIX", "exchange": "XNYS", "as_of": "2025-02-15"},
    )
    issuer_id = resolved_after_cli["issuer_id"]
    inst_id = resolved_after_cli["instrument_id"]
    listing_id = resolved_after_cli["listing_id"]

    # 3. Direct UI curation endpoints on top of ingested entities
    # PUT filing upsert returns 201 on create and 200 on idempotent update
    upsert_1 = await api.put(
        "/api/v1/filings/by-accession/0005000001-25-000777",
        json={
            "issuer_id": issuer_id,
            "filing_type": "8-K",
            "filing_date": "2025-02-10",
            "accepted_at": "2025-02-10T15:00:00Z",
        },
    )
    api.assert_status(upsert_1, 201)
    assert upsert_1.json()["created"] is True

    upsert_2 = await api.put(
        "/api/v1/filings/by-accession/0005000001-25-000777",
        json={
            "issuer_id": issuer_id,
            "filing_type": "8-K",
            "filing_date": "2025-02-10",
            "accepted_at": "2025-02-10T15:00:00Z",
        },
    )
    api.assert_status(upsert_2, 200)
    assert upsert_2.json()["created"] is False

    # Add cross-listing with identical ticker 'CLIX' on XNAS to trigger 409 ambiguous_resolution
    await api.post_json(
        f"/api/v1/instruments/{inst_id}/listings/with-ticker",
        expected_status=201,
        json={
            "exchange": "XNAS",
            "currency": "USD",
            "is_primary": False,
            "listed_date": "2025-02-01",
            "ticker": "CLIX",
        },
    )

    # 4. RFC 9457 Problem Details contract verification at the UI boundary
    # 404 entity_not_found
    missing_resp = await api.get(f"/api/v1/issuers/{uuid4()}")
    api.assert_problem(missing_resp, status=404, code="entity_not_found")

    # 409 ambiguous_resolution (must include matches list)
    ambig_resp = await api.get(
        "/api/v1/resolve/ticker",
        params={"ticker": "CLIX", "as_of": "2025-02-15"},
    )
    ambig_body = api.assert_problem(
        ambig_resp,
        status=409,
        code="ambiguous_resolution",
        require_matches=True,
    )
    assert {m["exchange"] for m in ambig_body["matches"]} == {"XNAS", "XNYS"}

    # 409 temporal_overlap (overlapping ticker interval on same listing)
    overlap_resp = await api.post(
        f"/api/v1/listings/{listing_id}/tickers",
        json={"ticker": "OVLP", "valid_from": "2025-02-10"},
    )
    api.assert_problem(overlap_resp, status=409, code="temporal_overlap")

    # 409 duplicate_entity (duplicate accession on POST /api/v1/filings)
    dup_filing_resp = await api.post(
        "/api/v1/filings",
        json={
            "issuer_id": issuer_id,
            "accession_number": "0005000001-24-000001",
            "filing_type": "10-K",
            "filing_date": "2024-02-20",
            "accepted_at": "2024-02-20T16:00:00Z",
        },
    )
    api.assert_problem(dup_filing_resp, status=409, code="duplicate_entity")

    # 409 temporal_validation_error (lineage cycle detection via corporate-actions API)
    other_iss = await api.post_json(
        "/api/v1/issuers/with-history",
        expected_status=201,
        json={
            "history": {
                "legal_name": "Cycle Target Inc",
                "cik": "0005000002",
                "country": "US",
                "valid_from": "2020-01-02",
            }
        },
    )
    other_inst = await api.post_json(
        f"/api/v1/issuers/{other_iss['issuer']['issuer_id']}/instruments",
        expected_status=201,
        json={"security_type": "common_stock", "is_primary": True},
    )
    await api.post_json(
        "/api/v1/lineage",
        expected_status=201,
        json={
            "predecessor_instrument_id": inst_id,
            "successor_instrument_id": other_inst["instrument_id"],
            "event_type": "spinoff",
            "effective_date": "2025-03-01",
            "ratio": "0.5",
        },
    )
    cycle_resp = await api.post(
        "/api/v1/corporate-actions/apply",
        json={
            "event": {
                "action_type": "merger",
                "source": "ui_cycle",
                "external_event_id": "cycle-01",
                "effective_date": "2025-04-01",
                "predecessor": {"instrument_id": other_inst["instrument_id"]},
                "successor": {"instrument_id": inst_id},
                "ratio": "1",
            }
        },
    )
    api.assert_problem(
        cycle_resp,
        status=409,
        code="temporal_validation_error",
        detail_contains="LINEAGE_CYCLE_DETECTED",
    )

    # 422 validation_error (start_date > end_date on /universe/range & bad schema body)
    bad_range_resp = await api.get(
        "/api/v1/universe/range",
        params={"start_date": "2025-05-01", "end_date": "2025-01-01"},
    )
    api.assert_problem(bad_range_resp, status=422, code="validation_error")

    bad_payload_resp = await api.post(
        "/api/v1/issuers",
        json={"unknown_extra_field": True},
    )
    api.assert_problem(
        bad_payload_resp,
        status=422,
        code="validation_error",
        require_errors=True,
    )
