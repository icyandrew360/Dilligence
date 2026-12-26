"""PostgreSQL integration tests for SEC-only to OpenFIGI upgrade and SCD2 history preservation."""

from __future__ import annotations

from datetime import date
from typing import Any

from sw.core.database.postgres import PostgresClient
from sw.core.ingestion.enums import IngestionMode, IngestionScope, RunStatus
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.ingestion.models import SecTickerEntry
from sw.security_master.ingestion.pipeline.orchestrator import ReferenceIngestionOrchestrator
from sw.security_master.services import ResolutionService

from .conftest import SyntheticNamespace, make_bundle, openfigi_result


async def test_sec_only_to_openfigi_upgrade_and_scd2_history_preservation(
    ingestion_env: tuple[
        PostgresClient, ReferenceIngestionOrchestrator, SyntheticNamespace, list[Any]
    ],
) -> None:
    postgres, orch, ns, run_ids = ingestion_env
    cik_goog = ns.next_cik()
    t_goog = ns.ticker("GG")
    t_googl = ns.ticker("GL")
    sub_v1 = {
        "cik": cik_goog,
        "name": "Alphabet Test Inc.",
        "stateOfIncorporation": "DE",
        "formerNames": [],
        "filings": {
            "recent": {
                "accessionNumber": [ns.accession(cik_goog, "000001")],
                "form": ["10-K"],
                "filingDate": ["2024-01-31"],
                "reportDate": ["2023-12-31"],
                "acceptanceDateTime": ["2024-01-31T17:00:00.000Z"],
                "primaryDocument": ["goog-10k.htm"],
            },
            "files": [],
        },
    }
    bundle_v1 = make_bundle(
        cik=cik_goog,
        submissions=sub_v1,
        ticker_entries=[
            SecTickerEntry(
                cik=cik_goog, name="Alphabet Test Inc.", ticker=t_goog, exchange="Nasdaq"
            ),
            SecTickerEntry(
                cik=cik_goog, name="Alphabet Test Inc.", ticker=t_googl, exchange="Nasdaq"
            ),
        ],
    )

    # Run #1: SEC-only (--skip-openfigi) creates 2 distinct instruments & 2 distinct listings
    run1 = await orch.run_bundles(
        mode=IngestionMode.BOOTSTRAP,
        scope=IngestionScope.SUBSET,
        as_of_date=date(2025, 2, 1),
        bundles=[bundle_v1],
        skip_openfigi=True,
    )
    run_ids.append(run1.run_id)
    assert run1.status == RunStatus.SUCCEEDED
    assert run1.metrics_json["instruments_created"] == 2
    assert run1.metrics_json["listings_created"] == 2

    # Run #2: Upgrade with OpenFIGI enabled (same SEC payload!)
    # Must NOT short-circuit on SEC SHA, must adopt both instruments without duplicates or TICKER_CONFLICT.
    figi_map = dict(
        [
            openfigi_result(
                t_goog,
                "XNAS",
                [
                    {
                        "figi": ns.figi("GGEX"),
                        "compositeFIGI": ns.figi("GGCM"),
                        "shareClassFIGI": ns.figi("GGSC"),
                        "ticker": t_goog,
                        "name": "ALPHABET TEST INC-CL C",
                        "exchCode": "UW",
                        "securityType": "Common Stock",
                    }
                ],
            ),
            openfigi_result(
                t_googl,
                "XNAS",
                [
                    {
                        "figi": ns.figi("GLEX"),
                        "compositeFIGI": ns.figi("GLCM"),
                        "shareClassFIGI": ns.figi("GLSC"),
                        "ticker": t_googl,
                        "name": "ALPHABET TEST INC-CL A",
                        "exchCode": "UW",
                        "securityType": "Common Stock",
                    }
                ],
            ),
        ]
    )
    run2 = await orch.run_bundles(
        mode=IngestionMode.INCREMENTAL,
        scope=IngestionScope.SUBSET,
        as_of_date=date(2025, 2, 1),
        bundles=[bundle_v1],
        skip_openfigi=False,
        openfigi_override_results=figi_map,
    )
    run_ids.append(run2.run_id)
    assert run2.status == RunStatus.SUCCEEDED
    assert run2.metrics_json["issuers_skipped_unchanged"] == 0
    assert run2.metrics_json["instruments_created"] == 0
    assert run2.metrics_json["instruments_adopted"] == 2
    assert run2.metrics_json["listings_created"] == 0
    assert run2.metrics_json["quarantine_errors"] == 0

    # Verify share_class_figi was backfilled on the adopted instruments
    async with SecurityMasterUnitOfWork(postgres) as uow:
        inst_c = await uow.instruments.get_by_share_class_figi(ns.figi("GGSC"))
        inst_a = await uow.instruments.get_by_share_class_figi(ns.figi("GLSC"))
        assert inst_c is not None and inst_a is not None
        assert inst_c.instrument_id != inst_a.instrument_id
        assert inst_c.share_class == "Class C"
        assert inst_a.share_class == "Class A"

    # Run #3 (as_of + 1 day): Legal name change + ticker change -> preserves historical SCD2 rows!
    t_goog_new = ns.ticker("G2")
    sub_v2 = {**sub_v1, "name": "Alphabet Holdings Test Inc."}
    bundle_v2 = make_bundle(
        cik=cik_goog,
        submissions=sub_v2,
        ticker_entries=[
            SecTickerEntry(
                cik=cik_goog,
                name="Alphabet Holdings Test Inc.",
                ticker=t_goog_new,
                exchange="Nasdaq",
            ),
            SecTickerEntry(
                cik=cik_goog, name="Alphabet Holdings Test Inc.", ticker=t_googl, exchange="Nasdaq"
            ),
        ],
    )
    figi_map_v2 = dict(
        [
            openfigi_result(
                t_goog_new,
                "XNAS",
                [
                    {
                        "figi": ns.figi("GGEX"),
                        "compositeFIGI": ns.figi("GGCM"),
                        "shareClassFIGI": ns.figi("GGSC"),
                        "ticker": t_goog_new,
                        "name": "ALPHABET HOLDINGS TEST INC-CL C",
                        "exchCode": "UW",
                        "securityType": "Common Stock",
                    }
                ],
            ),
            openfigi_result(
                t_googl,
                "XNAS",
                [
                    {
                        "figi": ns.figi("GLEX"),
                        "compositeFIGI": ns.figi("GLCM"),
                        "shareClassFIGI": ns.figi("GLSC"),
                        "ticker": t_googl,
                        "name": "ALPHABET HOLDINGS TEST INC-CL A",
                        "exchCode": "UW",
                        "securityType": "Common Stock",
                    }
                ],
            ),
        ]
    )
    run3 = await orch.run_bundles(
        mode=IngestionMode.INCREMENTAL,
        scope=IngestionScope.SUBSET,
        as_of_date=date(2025, 2, 2),
        bundles=[bundle_v2],
        openfigi_override_results=figi_map_v2,
    )
    run_ids.append(run3.run_id)
    assert run3.status == RunStatus.SUCCEEDED
    assert run3.metrics_json["issuer_history_transitioned"] == 1
    assert run3.metrics_json["tickers_transitioned"] == 1

    res_svc = ResolutionService(postgres)
    old_res = await res_svc.resolve_ticker(t_goog, date(2025, 2, 1), exchange="XNAS")
    new_res = await res_svc.resolve_ticker(t_goog_new, date(2025, 2, 2), exchange="XNAS")
    assert old_res is not None
    assert old_res.legal_name == "Alphabet Test Inc."
    assert old_res.valid_to == date(2025, 2, 2)
    assert new_res is not None
    assert new_res.legal_name == "Alphabet Holdings Test Inc."
    assert new_res.valid_from == date(2025, 2, 2)
    assert old_res.listing_id == new_res.listing_id
