"""Reference data ingestion pipeline (bundles, live SEC/OpenFIGI, and offline raw-store replay)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Sequence
from datetime import date
from pathlib import Path
from uuid import UUID

from sw.core.audit.enums import (
    IngestionMode,
    IngestionScope,
    QuarantineSeverity,
    QuarantineStage,
    RunStatus,
)
from sw.core.audit.models import IngestionRunRecord, QuarantineEvent
from sw.core.audit.run_repo import RunAuditRepository
from sw.core.database.postgres import PostgresClient
from sw.core.ingestion.raw_store import LocalRawArtifactStore, RawArtifactStore
from sw.security_master.domain.models.issuer import normalize_cik
from sw.security_master.ingestion.config import DEFAULT_CORE_FILING_TYPES, IngestionSettings
from sw.security_master.ingestion.connectors.openfigi import OpenFigiConnector
from sw.security_master.ingestion.connectors.sec_edgar import SecEdgarConnector
from sw.security_master.ingestion.metrics import IssuerReconcileOutcome, RunMetrics
from sw.security_master.ingestion.models import IssuerRawBundle
from sw.security_master.ingestion.normalization.assembler import (
    build_normalized_instruments,
    compute_issuer_input_fingerprint,
    resolve_effective_ticker_entries,
)
from sw.security_master.ingestion.normalization.openfigi_matcher import (
    OpenFigiLookupKey,
    OpenFigiLookupResult,
    lookup_key_for_ticker_entry,
)
from sw.security_master.ingestion.normalization.sec_parser import parse_sec_submissions
from sw.security_master.ingestion.pipelines.absence_monitor import SnapshotAbsenceMonitor
from sw.security_master.ingestion.pipelines.live_source import (
    fetch_company_tickers_snapshot,
    iter_live_http_batches,
    iter_live_zip_batches,
)
from sw.security_master.ingestion.pipelines.openfigi_resolver import (
    OpenFigiResolutionCoordinator,
)
from sw.security_master.ingestion.pipelines.replay_source import (
    iter_replay_batches,
    load_replay_ticker_entries,
)
from sw.security_master.ingestion.reconciliation import IdempotentReconciler
from sw.security_master.ingestion.storage.schema import ensure_security_master_ingestion_schema
from sw.security_master.persistence.unit_of_work import SecurityMasterUnitOfWork

logger = logging.getLogger(__name__)


class ReferenceIngestionPipeline:
    """Coordinates fetch, raw archival, OpenFIGI enrichment, reconciliation, and audit logging."""

    PIPELINE_NAME = "reference_master_sec_openfigi"

    def __init__(
        self,
        postgres: PostgresClient,
        settings: IngestionSettings,
        *,
        raw_store: RawArtifactStore | None = None,
        sec_connector: SecEdgarConnector | None = None,
        openfigi_connector: OpenFigiConnector | None = None,
    ) -> None:
        self._postgres = postgres
        self._settings = settings
        self._raw_store = raw_store or LocalRawArtifactStore(settings.ingestion_raw_store_dir)
        self._owns_sec = sec_connector is None
        self._owns_figi = openfigi_connector is None
        self._sec = sec_connector or SecEdgarConnector(settings)
        self._figi = openfigi_connector or OpenFigiConnector(settings)
        self._openfigi_resolver = OpenFigiResolutionCoordinator(
            postgres, self._raw_store, self._figi
        )
        self._absence_monitor = SnapshotAbsenceMonitor(postgres)
        self._reconciler = IdempotentReconciler(
            filing_batch_size=settings.ingestion_filing_batch_size
        )

    async def close(self) -> None:
        if self._owns_sec:
            await self._sec.close()
        if self._owns_figi:
            await self._figi.close()

    async def ensure_schema(self) -> None:
        async with self._postgres.connection() as conn, conn.transaction():
            await ensure_security_master_ingestion_schema(conn)

    async def run_bundles(
        self,
        *,
        mode: IngestionMode,
        scope: IngestionScope,
        as_of_date: date,
        bundles: Sequence[IssuerRawBundle],
        company_tickers_ciks: set[str] | None = None,
        skip_openfigi: bool = False,
        force_reprocess: bool = False,
        all_forms: bool = False,
        require_accepted_at: bool = False,
        openfigi_override_results: dict[OpenFigiLookupKey, OpenFigiLookupResult] | None = None,
    ) -> IngestionRunRecord:
        """Execute full pipeline over pre-fetched/archived IssuerRawBundle payloads."""
        run = await self._create_run(
            mode=mode,
            scope=scope,
            as_of_date=as_of_date,
            config_json={
                "skip_openfigi": skip_openfigi,
                "force_reprocess": force_reprocess,
                "all_forms": all_forms,
                "require_accepted_at": require_accepted_at,
                "parser_version": self._settings.ingestion_parser_version,
                "bundle_count": len(bundles),
            },
        )
        metrics = RunMetrics()
        batch_size = self._settings.ingestion_batch_size

        async def _chunked() -> AsyncIterator[tuple[list[IssuerRawBundle], list[QuarantineEvent]]]:
            for start in range(0, len(bundles), batch_size):
                yield list(bundles[start : start + batch_size]), []

        try:
            return await self._execute_bundle_stream(
                run_id=run.run_id,
                scope=scope,
                as_of_date=as_of_date,
                batch_stream=_chunked(),
                company_tickers_ciks=company_tickers_ciks,
                skip_openfigi=skip_openfigi,
                openfigi_cache_only=False,
                openfigi_override_results=openfigi_override_results,
                force_reprocess=force_reprocess,
                all_forms=all_forms,
                require_accepted_at=require_accepted_at,
                metrics=metrics,
            )
        except Exception as exc:
            logger.exception("Ingestion run %s aborted", run.run_id)
            return await self._fail_run(run_id=run.run_id, metrics=metrics, exc=exc)

    async def run_live(
        self,
        *,
        mode: IngestionMode,
        as_of_date: date,
        ciks: Sequence[str] | None = None,
        limit: int | None = None,
        zip_path: Path | None = None,
        skip_openfigi: bool = False,
        backfill_filings: bool = False,
        force_reprocess: bool = False,
        all_forms: bool = False,
        require_accepted_at: bool = False,
    ) -> IngestionRunRecord:
        """Fetch live SEC EDGAR + OpenFIGI payloads in bounded batches, archive, and reconcile."""
        scope = (
            IngestionScope.SUBSET
            if (ciks is not None or limit is not None)
            else IngestionScope.FULL
        )
        run = await self._create_run(
            mode=mode,
            scope=scope,
            as_of_date=as_of_date,
            config_json={
                "skip_openfigi": skip_openfigi,
                "backfill_filings": backfill_filings,
                "force_reprocess": force_reprocess,
                "all_forms": all_forms,
                "require_accepted_at": require_accepted_at,
                "parser_version": self._settings.ingestion_parser_version,
                "requested_cik_count": len(ciks) if ciks is not None else None,
                "limit": limit,
                "zip_path": str(zip_path) if zip_path else None,
            },
        )
        metrics = RunMetrics()
        try:
            entries_by_cik = await fetch_company_tickers_snapshot(
                self._postgres,
                self._raw_store,
                self._sec,
                run_id=run.run_id,
            )
            target_ciks = (
                [normalize_cik(c) for c in ciks]
                if ciks is not None
                else sorted(entries_by_cik.keys())
            )
            if limit is not None:
                target_ciks = target_ciks[:limit]

            if mode == IngestionMode.BOOTSTRAP and (
                zip_path is not None or scope == IngestionScope.FULL
            ):
                stream = iter_live_zip_batches(
                    self._postgres,
                    self._raw_store,
                    self._sec,
                    self._settings,
                    run_id=run.run_id,
                    target_cik_set=set(target_ciks),
                    entries_by_cik=entries_by_cik,
                    zip_path=zip_path,
                )
            else:
                stream = iter_live_http_batches(
                    self._postgres,
                    self._raw_store,
                    self._sec,
                    self._settings,
                    run_id=run.run_id,
                    target_ciks=target_ciks,
                    entries_by_cik=entries_by_cik,
                    mode=mode,
                    backfill_filings=backfill_filings,
                )

            return await self._execute_bundle_stream(
                run_id=run.run_id,
                scope=scope,
                as_of_date=as_of_date,
                batch_stream=stream,
                company_tickers_ciks=set(entries_by_cik.keys()),
                skip_openfigi=skip_openfigi,
                openfigi_cache_only=False,
                openfigi_override_results=None,
                force_reprocess=force_reprocess,
                all_forms=all_forms,
                require_accepted_at=require_accepted_at,
                metrics=metrics,
            )
        except Exception as exc:
            logger.exception("Ingestion run %s aborted", run.run_id)
            return await self._fail_run(run_id=run.run_id, metrics=metrics, exc=exc)

    async def run_replay(
        self,
        *,
        as_of_date: date,
        ciks: Sequence[str] | None = None,
        skip_openfigi: bool = False,
        force_reprocess: bool = False,
        all_forms: bool = False,
        require_accepted_at: bool = False,
    ) -> IngestionRunRecord:
        """Deterministically replay archived raw_artifact payloads with zero external HTTP calls."""
        normalized_ciks = [normalize_cik(c) for c in ciks] if ciks is not None else None
        scope = IngestionScope.SUBSET if normalized_ciks is not None else IngestionScope.FULL

        run = await self._create_run(
            mode=IngestionMode.REPLAY,
            scope=scope,
            as_of_date=as_of_date,
            config_json={
                "skip_openfigi": skip_openfigi,
                "force_reprocess": force_reprocess,
                "all_forms": all_forms,
                "require_accepted_at": require_accepted_at,
                "parser_version": self._settings.ingestion_parser_version,
                "requested_cik_count": len(normalized_ciks)
                if normalized_ciks is not None
                else None,
            },
        )
        metrics = RunMetrics()
        try:
            entries_by_cik = await load_replay_ticker_entries(self._postgres, self._raw_store)

            async def _replay_stream() -> (
                AsyncIterator[tuple[list[IssuerRawBundle], list[QuarantineEvent]]]
            ):
                async for batch in iter_replay_batches(
                    self._postgres,
                    self._raw_store,
                    normalized_ciks=normalized_ciks,
                    entries_by_cik=entries_by_cik,
                    batch_size=self._settings.ingestion_batch_size,
                ):
                    yield batch, []

            return await self._execute_bundle_stream(
                run_id=run.run_id,
                scope=scope,
                as_of_date=as_of_date,
                batch_stream=_replay_stream(),
                company_tickers_ciks=set(entries_by_cik.keys()) if entries_by_cik else None,
                skip_openfigi=skip_openfigi,
                openfigi_cache_only=True,
                openfigi_override_results=None,
                force_reprocess=force_reprocess,
                all_forms=all_forms,
                require_accepted_at=require_accepted_at,
                metrics=metrics,
            )
        except Exception as exc:
            logger.exception("Ingestion run %s aborted", run.run_id)
            return await self._fail_run(run_id=run.run_id, metrics=metrics, exc=exc)

    # ------------------------------------------------------------------
    # Internal batch execution & run lifecycle helpers
    # ------------------------------------------------------------------

    async def _create_run(
        self,
        *,
        mode: IngestionMode,
        scope: IngestionScope,
        as_of_date: date,
        config_json: dict[str, object],
    ) -> IngestionRunRecord:
        async with self._postgres.connection() as conn, conn.transaction():
            return await RunAuditRepository(conn).create_run(
                pipeline_name=self.PIPELINE_NAME,
                mode=mode,
                scope=scope,
                as_of_date=as_of_date,
                config_json=config_json,
            )

    async def _flush_quarantine(
        self,
        run_id: UUID,
        events: Sequence[QuarantineEvent],
        metrics: RunMetrics,
    ) -> None:
        if not events:
            return
        for ev in events:
            metrics.record_quarantine(ev.severity)
        async with self._postgres.connection() as conn, conn.transaction():
            await RunAuditRepository(conn).insert_quarantine_records(run_id, events)

    async def _process_issuer_bundle(
        self,
        *,
        run_id: UUID,
        bundle: IssuerRawBundle,
        openfigi_results: dict[OpenFigiLookupKey, OpenFigiLookupResult],
        as_of_date: date,
        skip_openfigi: bool,
        force_reprocess: bool,
        allowed_filing_types: frozenset[str] | None,
        require_accepted_at: bool,
        metrics: RunMetrics,
        metrics_lock: asyncio.Lock,
    ) -> None:
        parse_quarantine: list[QuarantineEvent] = []
        try:
            submissions_json = json.loads(bundle.submissions_bytes.decode("utf-8"))
            paginated_jsons = [
                json.loads(page_bytes.decode("utf-8"))
                for _, page_bytes, _ in bundle.paginated_pages
            ]
            ticker_entries = resolve_effective_ticker_entries(
                bundle.cik,
                bundle.ticker_entries,
                submissions_json,
            )
            parsed_issuer = parse_sec_submissions(
                submissions_json,
                as_of_date=as_of_date,
                paginated_payloads=paginated_jsons,
                allowed_filing_types=allowed_filing_types,
                require_accepted_at=require_accepted_at,
                quarantine_out=parse_quarantine,
                filings_backfilled=bundle.filings_backfilled,
            )
            instruments = build_normalized_instruments(
                cik_10=parsed_issuer.cik,
                legal_name=parsed_issuer.legal_name,
                ticker_entries=ticker_entries,
                openfigi_results=openfigi_results,
                skip_openfigi=skip_openfigi,
                quarantine_out=parse_quarantine,
            )
            full_issuer = parsed_issuer.model_copy(update={"instruments": instruments})

            openfigi_hashes: list[tuple[str, str]] = []
            if not skip_openfigi:
                for entry in ticker_entries:
                    key = lookup_key_for_ticker_entry(entry)
                    res = openfigi_results.get(key)
                    if res is not None:
                        openfigi_hashes.append(
                            (
                                f"{key.id_type}:{key.id_value}:{key.exchange_filter}",
                                res.response_sha256,
                            )
                        )

            fingerprint = compute_issuer_input_fingerprint(
                parser_version=self._settings.ingestion_parser_version,
                submissions_sha256=bundle.submissions_sha256,
                paginated_sha256s=[sha for _, _, sha in bundle.paginated_pages],
                ticker_entries=ticker_entries,
                skip_openfigi=skip_openfigi,
                openfigi_hashes=openfigi_hashes,
                allowed_filing_types=allowed_filing_types,
                require_accepted_at=require_accepted_at,
            )

            async with SecurityMasterUnitOfWork(self._postgres) as uow:
                outcome: IssuerReconcileOutcome = await self._reconciler.reconcile_issuer(
                    uow,
                    full_issuer,
                    run_id=run_id,
                    as_of_date=as_of_date,
                    input_fingerprint_sha256=fingerprint,
                    parser_version=self._settings.ingestion_parser_version,
                    force_reprocess=force_reprocess,
                )

            all_quarantine = parse_quarantine + outcome.quarantine_events
            async with metrics_lock:
                metrics.apply_outcome(
                    outcome,
                    synthesized_accepted_at=full_issuer.filings_synthesized_accepted_at,
                )
                await self._flush_quarantine(run_id, all_quarantine, metrics)

        except Exception as exc:
            logger.exception("Failed processing issuer CIK %s", bundle.cik)
            fatal_event = QuarantineEvent(
                source="sec_edgar",
                entity_key=bundle.cik,
                stage=QuarantineStage.PERSIST,
                severity=QuarantineSeverity.ERROR,
                failure_code="ISSUER_RECONCILE_FAILED",
                detail=f"Unhandled error reconciling CIK {bundle.cik}: {exc}",
                payload_json={"cik": bundle.cik, "error_type": type(exc).__name__},
            )
            async with metrics_lock:
                metrics.issuers_seen += 1
                metrics.issuers_failed += 1
                await self._flush_quarantine(run_id, [*parse_quarantine, fatal_event], metrics)

    async def _process_bundle_batch(
        self,
        *,
        run_id: UUID,
        bundles: Sequence[IssuerRawBundle],
        fetch_failures: Sequence[QuarantineEvent],
        as_of_date: date,
        skip_openfigi: bool,
        openfigi_cache_only: bool,
        openfigi_override_results: dict[OpenFigiLookupKey, OpenFigiLookupResult] | None,
        force_reprocess: bool,
        allowed_filing_types: frozenset[str] | None,
        require_accepted_at: bool,
        metrics: RunMetrics,
        metrics_lock: asyncio.Lock,
    ) -> None:
        if fetch_failures:
            async with metrics_lock:
                metrics.issuers_seen += len(fetch_failures)
                metrics.issuers_failed += len(fetch_failures)
                await self._flush_quarantine(run_id, fetch_failures, metrics)

        if not bundles:
            return

        openfigi_results: dict[OpenFigiLookupKey, OpenFigiLookupResult] = {}
        if not skip_openfigi:
            if openfigi_override_results is not None:
                openfigi_results = dict(openfigi_override_results)
            else:
                openfigi_results = await self._openfigi_resolver.resolve_for_bundles(
                    run_id=run_id,
                    bundles=bundles,
                    metrics=metrics,
                    cache_only=openfigi_cache_only,
                )

        semaphore = asyncio.Semaphore(self._settings.ingestion_max_concurrency)

        async def _worker(bundle: IssuerRawBundle) -> None:
            async with semaphore:
                await self._process_issuer_bundle(
                    run_id=run_id,
                    bundle=bundle,
                    openfigi_results=openfigi_results,
                    as_of_date=as_of_date,
                    skip_openfigi=skip_openfigi,
                    force_reprocess=force_reprocess,
                    allowed_filing_types=allowed_filing_types,
                    require_accepted_at=require_accepted_at,
                    metrics=metrics,
                    metrics_lock=metrics_lock,
                )

        await asyncio.gather(*(_worker(b) for b in bundles))

    async def _execute_bundle_stream(
        self,
        *,
        run_id: UUID,
        scope: IngestionScope,
        as_of_date: date,
        batch_stream: AsyncIterator[tuple[list[IssuerRawBundle], list[QuarantineEvent]]],
        company_tickers_ciks: set[str] | None,
        skip_openfigi: bool,
        openfigi_cache_only: bool,
        openfigi_override_results: dict[OpenFigiLookupKey, OpenFigiLookupResult] | None,
        force_reprocess: bool,
        all_forms: bool,
        require_accepted_at: bool,
        metrics: RunMetrics,
    ) -> IngestionRunRecord:
        allowed_forms = None if all_forms else DEFAULT_CORE_FILING_TYPES
        metrics_lock = asyncio.Lock()

        async for bundles, fetch_failures in batch_stream:
            await self._process_bundle_batch(
                run_id=run_id,
                bundles=bundles,
                fetch_failures=fetch_failures,
                as_of_date=as_of_date,
                skip_openfigi=skip_openfigi,
                openfigi_cache_only=openfigi_cache_only,
                openfigi_override_results=openfigi_override_results,
                force_reprocess=force_reprocess,
                allowed_filing_types=allowed_forms,
                require_accepted_at=require_accepted_at,
                metrics=metrics,
                metrics_lock=metrics_lock,
            )

        return await self._finalize_run(
            run_id=run_id,
            scope=scope,
            company_tickers_ciks=company_tickers_ciks,
            metrics=metrics,
        )

    async def _finalize_run(
        self,
        *,
        run_id: UUID,
        scope: IngestionScope,
        company_tickers_ciks: set[str] | None,
        metrics: RunMetrics,
    ) -> IngestionRunRecord:
        if scope == IngestionScope.FULL and company_tickers_ciks is not None:
            absence_events = await self._absence_monitor.detect_absent_ciks(
                seen_ciks=company_tickers_ciks
            )
            if absence_events:
                metrics.snapshot_absence_candidates += len(absence_events)
                await self._flush_quarantine(run_id, absence_events, metrics)

        final_status = (
            RunStatus.PARTIAL_SUCCESS
            if (metrics.issuers_failed > 0 or metrics.quarantine_errors > 0)
            else RunStatus.SUCCEEDED
        )
        async with self._postgres.connection() as conn, conn.transaction():
            return await RunAuditRepository(conn).finish_run(
                run_id,
                status=final_status,
                metrics=metrics,
            )

    async def _fail_run(
        self,
        *,
        run_id: UUID,
        metrics: RunMetrics,
        exc: Exception,
    ) -> IngestionRunRecord:
        async with self._postgres.connection() as conn, conn.transaction():
            return await RunAuditRepository(conn).finish_run(
                run_id,
                status=RunStatus.FAILED,
                metrics=metrics,
                error_summary=str(exc),
            )
