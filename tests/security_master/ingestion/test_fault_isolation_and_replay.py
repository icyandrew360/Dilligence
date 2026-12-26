"""PostgreSQL integration tests for fault isolation, live stubbed sync/ZIP, and offline replay."""

from __future__ import annotations

import json
import shutil
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

from sw.core.database.postgres import PostgresClient
from sw.core.ingestion.enums import (
    IngestionMode,
    IngestionScope,
    QuarantineSeverity,
    QuarantineStage,
    RunStatus,
)
from sw.core.ingestion.http import FetchedPayload
from sw.core.ingestion.persistence.run_repo import IngestionRunRepository
from sw.core.ingestion.raw_store.local import LocalRawArtifactStore
from sw.security_master.domain.models import FilingCreate
from sw.security_master.domain.repositories.unit_of_work import SecurityMasterUnitOfWork
from sw.security_master.ingestion.config import IngestionSettings
from sw.security_master.ingestion.connectors.openfigi import OpenFigiConnector
from sw.security_master.ingestion.connectors.sec_edgar import SecEdgarConnector
from sw.security_master.ingestion.models import IssuerRawBundle, SecTickerEntry
from sw.security_master.ingestion.persistence.crosswalk_repo import CrosswalkRepository
from sw.security_master.ingestion.pipeline.orchestrator import ReferenceIngestionOrchestrator

from .conftest import SyntheticNamespace, make_bundle


class _StubSecConnector(SecEdgarConnector):
    """In-memory SEC EDGAR connector supporting ETags, 304 Not Modified, and injected faults."""

    def __init__(
        self,
        settings: IngestionSettings,
        *,
        tickers_payload: bytes | None = None,
        tickers_etag: str = '"tickers-v1"',
        submissions_by_cik: dict[str, tuple[bytes, str]] | None = None,
        pages_by_name: dict[str, bytes] | None = None,
        failing_ciks: set[str] | None = None,
        fail_tickers: bool = False,
    ) -> None:
        super().__init__(settings)
        self._tickers_payload = tickers_payload or b'{"fields":["cik","name","ticker","exchange"],"data":[]}'
        self._tickers_etag = tickers_etag
        self._submissions_by_cik = submissions_by_cik or {}
        self._pages_by_name = pages_by_name or {}
        self._failing_ciks = failing_ciks or set()
        self._fail_tickers = fail_tickers
        self.ticker_fetch_calls = 0
        self.submission_fetch_calls: list[tuple[str, str | None]] = []

    async def fetch_company_tickers_exchange(
        self,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> FetchedPayload:
        self.ticker_fetch_calls += 1
        if self._fail_tickers:
            raise RuntimeError("SEC company_tickers_exchange 503 outage")
        if etag == self._tickers_etag:
            return FetchedPayload(payload=b"", etag=self._tickers_etag, not_modified=True)
        return FetchedPayload(
            payload=self._tickers_payload,
            content_type="application/json",
            etag=self._tickers_etag,
            not_modified=False,
        )

    async def fetch_submissions(
        self,
        cik: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> FetchedPayload:
        self.submission_fetch_calls.append((cik, etag))
        if cik in self._failing_ciks:
            raise RuntimeError(f"404 Not Found for CIK {cik}")
        payload, sub_etag = self._submissions_by_cik[cik]
        if etag == sub_etag:
            return FetchedPayload(payload=b"", etag=sub_etag, not_modified=True)
        return FetchedPayload(
            payload=payload,
            content_type="application/json",
            etag=sub_etag,
            not_modified=False,
        )

    async def fetch_submissions_page(
        self,
        filename: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> FetchedPayload:
        return FetchedPayload(
            payload=self._pages_by_name[filename],
            content_type="application/json",
            not_modified=False,
        )


class _StubOpenFigiConnector(OpenFigiConnector):
    """In-memory OpenFIGI connector tracking API calls and returning canned matches by idValue."""

    def __init__(
        self,
        settings: IngestionSettings,
        *,
        responses_by_ticker: dict[str, dict[str, Any]],
        fail_on_call: bool = False,
    ) -> None:
        super().__init__(settings)
        self._responses_by_ticker = responses_by_ticker
        self._fail_on_call = fail_on_call
        self.api_calls = 0

    async def _post_mapping_batch(
        self,
        jobs: list[dict[str, str]],
    ) -> tuple[list[dict[str, Any]], bytes]:
        if self._fail_on_call:
            raise AssertionError("OpenFIGI API must NOT be called during offline replay")
        self.api_calls += 1
        resp = [self._responses_by_ticker.get(j["idValue"], {"warning": "No match"}) for j in jobs]
        return resp, json.dumps(resp, sort_keys=True).encode("utf-8")


async def test_fault_isolation_co_registrants_quarantine_and_snapshot_absence(
    ingestion_env: tuple[
        PostgresClient, ReferenceIngestionOrchestrator, SyntheticNamespace, list[Any]
    ],
) -> None:
    postgres, orch, ns, run_ids = ingestion_env

    cik_a = ns.next_cik()
    cik_b = ns.next_cik()
    cik_bad = ns.next_cik()
    shared_ticker = ns.ticker("CL")
    shared_accession = ns.accession(cik_a, "999999")

    sub_a = {
        "cik": cik_a,
        "name": "Issuer A Corp",
        "stateOfIncorporation": "DE",
        "formerNames": [],
        "filings": {
            "recent": {
                "accessionNumber": [shared_accession],
                "form": ["10-K"],
                "filingDate": ["2024-03-01"],
                "reportDate": ["2023-12-31"],
                "acceptanceDateTime": ["2024-03-01T16:00:00.000Z"],
                "primaryDocument": ["a.htm"],
            },
            "files": [],
        },
    }
    bundle_a = make_bundle(
        cik=cik_a,
        submissions=sub_a,
        ticker_entries=[
            SecTickerEntry(cik=cik_a, name="Issuer A Corp", ticker=shared_ticker, exchange="NYSE")
        ],
    )

    run1 = await orch.run_bundles(
        mode=IngestionMode.BOOTSTRAP,
        scope=IngestionScope.SUBSET,
        as_of_date=date(2025, 3, 1),
        bundles=[bundle_a],
        skip_openfigi=True,
    )
    run_ids.append(run1.run_id)
    assert run1.status == RunStatus.SUCCEEDED

    # Verify single-row upsert_filing_by_accession preserves non-null return & zero updated_at churn.
    async with SecurityMasterUnitOfWork(postgres) as uow:
        existing_f = await uow.filings.get_by_accession(shared_accession)
        assert existing_f is not None
        again_f, created_again = await uow.filings.upsert_filing_by_accession(
            FilingCreate(
                issuer_id=existing_f.issuer_id,
                accession_number=existing_f.accession_number,
                filing_type=existing_f.filing_type,
                period_end_date=existing_f.period_end_date,
                filing_date=existing_f.filing_date,
                accepted_at=existing_f.accepted_at,
                source_url=existing_f.source_url,
            )
        )
        assert created_again is False
        assert again_f.filing_id == existing_f.filing_id
        assert again_f.updated_at == existing_f.updated_at

    # Issuer B collides on BOTH ticker (TICKER_CONFLICT) and co-registrant accession
    # (FILING_IMMUTABLE_MISMATCH); Issuer Bad has invalid JSON triggering whole-issuer failure.
    sub_b = {
        "cik": cik_b,
        "name": "Issuer B Corp",
        "stateOfIncorporation": "NY",
        "formerNames": [],
        "filings": {
            "recent": {
                "accessionNumber": [shared_accession, ns.accession(cik_b, "000002")],
                "form": ["10-K", "10-Q"],
                "filingDate": ["2024-03-01", "2024-05-01"],
                "reportDate": ["2023-12-31", "2024-03-31"],
                "acceptanceDateTime": ["2024-03-01T16:00:00.000Z", "2024-05-01T16:00:00.000Z"],
                "primaryDocument": ["b_shared.htm", "b_q1.htm"],
            },
            "files": [],
        },
    }
    bundle_b = make_bundle(
        cik=cik_b,
        submissions=sub_b,
        ticker_entries=[
            SecTickerEntry(cik=cik_b, name="Issuer B Corp", ticker=shared_ticker, exchange="NYSE")
        ],
    )
    bundle_bad = IssuerRawBundle(
        cik=cik_bad,
        submissions_bytes=b"{not valid json",
        submissions_sha256="badsha",
    )

    # Run #2 as FULL scope omitting cik_a -> triggers SNAPSHOT_ABSENCE_CANDIDATE!
    run2 = await orch.run_bundles(
        mode=IngestionMode.INCREMENTAL,
        scope=IngestionScope.FULL,
        as_of_date=date(2025, 3, 2),
        bundles=[bundle_b, bundle_bad],
        company_tickers_ciks={cik_b},
        skip_openfigi=True,
    )
    run_ids.append(run2.run_id)
    assert run2.status == RunStatus.PARTIAL_SUCCESS
    assert run2.metrics_json["issuers_created"] == 1
    assert run2.metrics_json["issuers_failed"] == 1
    assert run2.metrics_json["filings_inserted"] == 1
    assert run2.metrics_json["filings_immutable_mismatches"] == 1

    async with postgres.connection() as conn:
        run_repo = IngestionRunRepository(conn)
        crosswalk_repo = CrosswalkRepository(conn)
        q_records = await run_repo.list_quarantine_records(run_id=run2.run_id, limit=50)
        codes = {r.failure_code for r in q_records}
        assert "TICKER_CONFLICT" in codes
        assert "FILING_IMMUTABLE_MISMATCH" in codes
        assert "ISSUER_RECONCILE_FAILED" in codes
        assert "SNAPSHOT_ABSENCE_CANDIDATE" in codes
        absence = [
            r
            for r in q_records
            if r.failure_code == "SNAPSHOT_ABSENCE_CANDIDATE" and r.entity_key == cik_a
        ]
        assert len(absence) == 1
        assert absence[0].severity == QuarantineSeverity.INFO
        assert (
            await crosswalk_repo.get_entity_map(
                source="sec_edgar", entity_type="issuer", external_key=cik_bad
            )
            is None
        )

    # Verify Issuer A's filing issuer_id was NOT overwritten and Issuer A was NOT auto-delisted!
    async with SecurityMasterUnitOfWork(postgres) as uow:
        a_hist = await uow.issuers.find_by_cik(cik_a)
        assert len(a_hist) == 1
        issuer_a_obj = await uow.issuers.get_issuer(a_hist[0].issuer_id)
        assert issuer_a_obj is not None
        assert issuer_a_obj.status == "active"

        filing_after = await uow.filings.get_by_accession(shared_accession)
        assert filing_after is not None
        assert filing_after.issuer_id == a_hist[0].issuer_id


async def test_run_live_http_304_fallback_tickers_fetch_quarantine_and_offline_replay(
    ingestion_env: tuple[
        PostgresClient, ReferenceIngestionOrchestrator, SyntheticNamespace, list[Any]
    ],
    tmp_path: Path,
) -> None:
    """Exercise run_live (HTTP + 304 + fallback tickers + FETCH quarantine) and portable run_replay."""
    postgres, _, ns, run_ids = ingestion_env

    cik_listed = ns.next_cik()
    cik_fallback = ns.next_cik()
    cik_missing = ns.next_cik()
    t_listed = ns.ticker("LV")
    t_fallback = ns.ticker("FB")

    # company_tickers_exchange intentionally includes ONLY cik_listed (omits cik_fallback!)
    tickers_payload = json.dumps(
        {
            "fields": ["cik", "name", "ticker", "exchange"],
            "data": [[int(cik_listed), "Live Listed Corp", t_listed, "NYSE"]],
        }
    ).encode("utf-8")

    sub_listed = json.dumps(
        {
            "cik": cik_listed,
            "name": "Live Listed Corp",
            "stateOfIncorporation": "DE",
            "formerNames": [],
            "filings": {
                "recent": {
                    "accessionNumber": [ns.accession(cik_listed, "000001")],
                    "form": ["10-K"],
                    "filingDate": ["2024-03-01"],
                    "reportDate": ["2023-12-31"],
                    "acceptanceDateTime": ["2024-03-01T16:00:00.000Z"],
                    "primaryDocument": ["l.htm"],
                },
                "files": [],
            },
        }
    ).encode("utf-8")

    # cik_fallback is NOT in company_tickers_exchange, only in submissions.tickers/exchanges!
    sub_fallback = json.dumps(
        {
            "cik": cik_fallback,
            "name": "Fallback Ticker Corp",
            "stateOfIncorporation": "NY",
            "tickers": [t_fallback],
            "exchanges": ["NYSE"],
            "formerNames": [],
            "filings": {
                "recent": {
                    "accessionNumber": [ns.accession(cik_fallback, "000001")],
                    "form": ["10-K"],
                    "filingDate": ["2024-03-10"],
                    "reportDate": ["2023-12-31"],
                    "acceptanceDateTime": ["2024-03-10T16:00:00.000Z"],
                    "primaryDocument": ["fb.htm"],
                },
                "files": [],
            },
        }
    ).encode("utf-8")

    raw_dir_live = tmp_path / "live_raw_store"
    settings = IngestionSettings(
        ingestion_raw_store_dir=raw_dir_live,
        ingestion_batch_size=2,
        ingestion_max_concurrency=2,
    )
    sec_stub = _StubSecConnector(
        settings,
        tickers_payload=tickers_payload,
        submissions_by_cik={
            cik_listed: (sub_listed, '"sub-listed-v1"'),
            cik_fallback: (sub_fallback, '"sub-fallback-v1"'),
        },
        failing_ciks={cik_missing},
    )
    figi_stub = _StubOpenFigiConnector(
        settings,
        responses_by_ticker={
            t_listed: {
                "data": [
                    {
                        "figi": ns.figi("LVEX"),
                        "compositeFIGI": ns.figi("LVCM"),
                        "shareClassFIGI": ns.figi("LVSC"),
                        "ticker": t_listed,
                        "name": "LIVE LISTED CORP",
                        "exchCode": "UN",
                        "securityType": "Common Stock",
                    }
                ]
            },
            t_fallback: {
                "data": [
                    {
                        "figi": ns.figi("FBEX"),
                        "compositeFIGI": ns.figi("FBCM"),
                        "shareClassFIGI": ns.figi("FBSC"),
                        "ticker": t_fallback,
                        "name": "FALLBACK TICKER CORP",
                        "exchCode": "UN",
                        "securityType": "Common Stock",
                    }
                ]
            },
        },
    )

    live_orch = ReferenceIngestionOrchestrator(
        postgres,
        settings,
        raw_store=LocalRawArtifactStore(raw_dir_live),
        sec_connector=sec_stub,
        openfigi_connector=figi_stub,
    )

    # --- Live Run #1: 2 issuers succeed (including fallback OpenFIGI!), 1 quarantined at FETCH ---
    run1 = await live_orch.run_live(
        mode=IngestionMode.INCREMENTAL,
        as_of_date=date(2025, 4, 1),
        ciks=[cik_listed, cik_fallback, cik_missing],
    )
    run_ids.append(run1.run_id)
    assert run1.status == RunStatus.PARTIAL_SUCCESS
    assert run1.metrics_json["issuers_created"] == 2
    assert run1.metrics_json["issuers_failed"] == 1
    assert run1.metrics_json["openfigi_api_requests"] >= 1

    # Verify fallback ticker issuer received OpenFIGI share_class_figi!
    async with SecurityMasterUnitOfWork(postgres) as uow:
        fb_inst = await uow.instruments.get_by_share_class_figi(ns.figi("FBSC"))
        assert fb_inst is not None

    # Verify per-CIK fetch error was recorded with QuarantineStage.FETCH
    async with postgres.connection() as conn:
        q_rows = await IngestionRunRepository(conn).list_quarantine_records(run_id=run1.run_id)
        fetch_q = [r for r in q_rows if r.stage == QuarantineStage.FETCH]
        assert len(fetch_q) == 1
        assert fetch_q[0].entity_key == cik_missing
        assert fetch_q[0].failure_code == "SEC_FETCH_FAILED"

    # --- Live Run #2: Same ETags -> 304 Not Modified + 100% OpenFIGI cache hit + Layer 1 skip ---
    sec_stub._failing_ciks.clear()
    prev_api_calls = figi_stub.api_calls
    run2 = await live_orch.run_live(
        mode=IngestionMode.INCREMENTAL,
        as_of_date=date(2025, 4, 2),
        ciks=[cik_listed, cik_fallback],
    )
    run_ids.append(run2.run_id)
    assert run2.status == RunStatus.SUCCEEDED
    assert run2.metrics_json["issuers_skipped_unchanged"] == 2
    assert run2.metrics_json["openfigi_api_requests"] == 0
    assert run2.metrics_json["openfigi_cache_hits"] == 2
    assert figi_stub.api_calls == prev_api_calls
    # Confirm conditional ETag was passed on second fetch
    assert (cik_listed, '"sub-listed-v1"') in sec_stub.submission_fetch_calls

    # --- Offline Replay from a RELOCATED raw store directory (proves portable local:// URIs!) ---
    relocated_dir = tmp_path / "relocated_replay_store"
    shutil.copytree(raw_dir_live, relocated_dir)
    no_http_figi = _StubOpenFigiConnector(settings, responses_by_ticker={}, fail_on_call=True)
    replay_orch = ReferenceIngestionOrchestrator(
        postgres,
        settings.model_copy(update={"ingestion_raw_store_dir": relocated_dir}),
        raw_store=LocalRawArtifactStore(relocated_dir),
        sec_connector=sec_stub,
        openfigi_connector=no_http_figi,
    )
    run3 = await replay_orch.run_replay(
        as_of_date=date(2025, 4, 3),
        ciks=[cik_listed, cik_fallback],
        force_reprocess=True,
    )
    run_ids.append(run3.run_id)
    assert run3.status == RunStatus.SUCCEEDED
    assert run3.metrics_json["issuers_seen"] == 2
    assert run3.metrics_json["issuers_skipped_unchanged"] == 0
    assert run3.metrics_json["openfigi_cache_hits"] == 2
    assert run3.metrics_json["openfigi_api_requests"] == 0
    assert run3.metrics_json["filings_noop"] == 2


async def test_run_live_zip_bootstrap_and_pre_run_failure_audit(
    ingestion_env: tuple[
        PostgresClient, ReferenceIngestionOrchestrator, SyntheticNamespace, list[Any]
    ],
    tmp_path: Path,
) -> None:
    """Exercise ZIP bootstrap streaming in bounded batches and FAILED run audit on pre-run outage."""
    postgres, _, ns, run_ids = ingestion_env

    cik_1 = ns.next_cik()
    cik_2 = ns.next_cik()
    t_1 = ns.ticker("Z1")
    t_2 = ns.ticker("Z2")

    zip_path = tmp_path / "submissions.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr(
            f"CIK{cik_1}.json",
            json.dumps(
                {
                    "cik": cik_1,
                    "name": "Zip Corp One",
                    "stateOfIncorporation": "DE",
                    "formerNames": [],
                    "filings": {
                        "recent": {
                            "accessionNumber": [ns.accession(cik_1, "000001")],
                            "form": ["10-K"],
                            "filingDate": ["2024-02-01"],
                            "reportDate": ["2023-12-31"],
                            "acceptanceDateTime": ["2024-02-01T16:00:00.000Z"],
                            "primaryDocument": ["z1.htm"],
                        },
                        "files": [],
                    },
                }
            ),
        )
        zf.writestr(
            f"CIK{cik_2}.json",
            json.dumps(
                {
                    "cik": cik_2,
                    "name": "Zip Corp Two",
                    "stateOfIncorporation": "CA",
                    "formerNames": [],
                    "filings": {
                        "recent": {
                            "accessionNumber": [ns.accession(cik_2, "000001")],
                            "form": ["10-K"],
                            "filingDate": ["2024-02-02"],
                            "reportDate": ["2023-12-31"],
                            "acceptanceDateTime": ["2024-02-02T16:00:00.000Z"],
                            "primaryDocument": ["z2.htm"],
                        },
                        "files": [],
                    },
                }
            ),
        )

    tickers_payload = json.dumps(
        {
            "fields": ["cik", "name", "ticker", "exchange"],
            "data": [
                [int(cik_1), "Zip Corp One", t_1, "Nasdaq"],
                [int(cik_2), "Zip Corp Two", t_2, "NYSE"],
            ],
        }
    ).encode("utf-8")

    settings = IngestionSettings(
        ingestion_raw_store_dir=tmp_path / "zip_raw_store",
        ingestion_batch_size=1,  # Force multiple bounded batches
        ingestion_max_concurrency=2,
    )
    sec_ok = _StubSecConnector(settings, tickers_payload=tickers_payload)
    orch = ReferenceIngestionOrchestrator(
        postgres,
        settings,
        raw_store=LocalRawArtifactStore(settings.ingestion_raw_store_dir),
        sec_connector=sec_ok,
    )

    run_zip = await orch.run_live(
        mode=IngestionMode.BOOTSTRAP,
        as_of_date=date(2025, 5, 1),
        ciks=[cik_1, cik_2],
        zip_path=zip_path,
        skip_openfigi=True,
    )
    run_ids.append(run_zip.run_id)
    assert run_zip.status == RunStatus.SUCCEEDED
    assert run_zip.metrics_json["issuers_created"] == 2
    assert run_zip.metrics_json["listings_created"] == 2
    assert run_zip.metrics_json["filings_inserted"] == 2

    # Pre-run company_tickers_exchange failure MUST leave a FAILED record in ingestion_run.
    sec_failing = _StubSecConnector(settings, fail_tickers=True)
    orch_fail = ReferenceIngestionOrchestrator(
        postgres,
        settings,
        raw_store=LocalRawArtifactStore(settings.ingestion_raw_store_dir),
        sec_connector=sec_failing,
    )
    run_failed = await orch_fail.run_live(
        mode=IngestionMode.INCREMENTAL,
        as_of_date=date(2025, 5, 2),
        ciks=[cik_1],
        skip_openfigi=True,
    )
    run_ids.append(run_failed.run_id)
    assert run_failed.status == RunStatus.FAILED
    assert run_failed.error_summary is not None
    assert "503 outage" in run_failed.error_summary
