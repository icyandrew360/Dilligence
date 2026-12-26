"""Live SEC EDGAR acquisition (company_tickers, ZIP bootstrap, and concurrent conditional GETs)."""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from uuid import UUID

from sw.ingestion.config import IngestionSettings
from sw.ingestion.connectors.sec_edgar import SecEdgarConnector
from sw.ingestion.connectors.sec_zip import iter_submissions_zip_grouped
from sw.ingestion.enums import IngestionMode, QuarantineSeverity, QuarantineStage
from sw.ingestion.models import IssuerRawBundle, QuarantineEvent, SecTickerEntry
from sw.ingestion.normalization.sec_parser import parse_company_tickers_exchange
from sw.ingestion.persistence.artifact_repo import RawArtifactRepository
from sw.ingestion.persistence.crosswalk_repo import CrosswalkRepository
from sw.ingestion.raw_store.base import RawArtifactStore
from sw.security_master.database.db.postgres import PostgresClient

logger = logging.getLogger(__name__)


async def archive_raw_payload(
    postgres: PostgresClient,
    raw_store: RawArtifactStore,
    *,
    run_id: UUID,
    source: str,
    artifact_type: str,
    entity_key: str,
    payload: bytes,
    http_etag: str | None = None,
    http_last_modified: str | None = None,
) -> tuple[UUID, str]:
    """Persist raw bytes to content-addressed storage and record their immutable manifest row."""
    stored = raw_store.put(source, artifact_type, payload)
    async with postgres.connection() as conn, conn.transaction():
        rec = await RawArtifactRepository(conn).record_raw_artifact(
            run_id=run_id,
            source=source,
            artifact_type=artifact_type,
            entity_key=entity_key,
            content_sha256=stored.content_sha256,
            storage_uri=stored.storage_uri,
            byte_size=stored.byte_size,
            http_etag=http_etag,
            http_last_modified=http_last_modified,
        )
    return rec.artifact_id, stored.content_sha256


async def fetch_company_tickers_snapshot(
    postgres: PostgresClient,
    raw_store: RawArtifactStore,
    sec: SecEdgarConnector,
    *,
    run_id: UUID,
) -> dict[str, list[SecTickerEntry]]:
    """Fetch SEC company_tickers_exchange.json with conditional GET and archive fresh payloads."""
    async with postgres.connection() as conn:
        latest_art = await RawArtifactRepository(conn).get_latest_raw_artifact(
            source="sec_edgar",
            artifact_type="company_tickers_exchange",
            entity_key="all",
        )

    can_reuse_cached = latest_art is not None and raw_store.exists(latest_art.storage_uri)
    fetched = await sec.fetch_company_tickers_exchange(
        etag=latest_art.http_etag if can_reuse_cached and latest_art else None,
        last_modified=latest_art.http_last_modified if can_reuse_cached and latest_art else None,
    )
    if fetched.not_modified and can_reuse_cached and latest_art is not None:
        tickers_bytes = raw_store.get(latest_art.storage_uri)
    else:
        tickers_bytes = fetched.payload
        await archive_raw_payload(
            postgres,
            raw_store,
            run_id=run_id,
            source="sec_edgar",
            artifact_type="company_tickers_exchange",
            entity_key="all",
            payload=tickers_bytes,
            http_etag=fetched.etag,
            http_last_modified=fetched.last_modified,
        )

    tickers_json = json.loads(tickers_bytes.decode("utf-8"))
    entries_by_cik: dict[str, list[SecTickerEntry]] = defaultdict(list)
    for entry in parse_company_tickers_exchange(tickers_json):
        entries_by_cik[entry.cik].append(entry)
    return entries_by_cik


async def iter_live_zip_batches(
    postgres: PostgresClient,
    raw_store: RawArtifactStore,
    sec: SecEdgarConnector,
    settings: IngestionSettings,
    *,
    run_id: UUID,
    target_cik_set: set[str],
    entries_by_cik: dict[str, list[SecTickerEntry]],
    zip_path: Path | None,
) -> AsyncIterator[tuple[list[IssuerRawBundle], list[QuarantineEvent]]]:
    """Stream submissions.zip in bounded issuer batches, archiving payloads as they are read."""
    effective_zip = zip_path
    if effective_zip is None:
        effective_zip = settings.ingestion_raw_store_dir / "sec_edgar" / "submissions.zip"
        await sec.download_submissions_zip(effective_zip)

    batch_size = settings.ingestion_batch_size
    batch: list[IssuerRawBundle] = []

    for z_bundle in iter_submissions_zip_grouped(
        effective_zip,
        target_ciks=target_cik_set,
        include_paginated=True,
    ):
        _, sub_sha = await archive_raw_payload(
            postgres,
            raw_store,
            run_id=run_id,
            source="sec_edgar",
            artifact_type="submissions",
            entity_key=z_bundle.cik,
            payload=z_bundle.primary_bytes,
        )
        archived_pages: list[tuple[str, bytes, str]] = []
        for page_name, page_bytes in z_bundle.paginated_pages:
            _, page_sha = await archive_raw_payload(
                postgres,
                raw_store,
                run_id=run_id,
                source="sec_edgar",
                artifact_type="submissions_page",
                entity_key=f"{z_bundle.cik}:{page_name}",
                payload=page_bytes,
            )
            archived_pages.append((page_name, page_bytes, page_sha))

        batch.append(
            IssuerRawBundle(
                cik=z_bundle.cik,
                submissions_bytes=z_bundle.primary_bytes,
                submissions_sha256=sub_sha,
                paginated_pages=tuple(archived_pages),
                ticker_entries=tuple(entries_by_cik.get(z_bundle.cik, ())),
                filings_backfilled=True,
            )
        )
        if len(batch) >= batch_size:
            yield batch, []
            batch = []

    if batch:
        yield batch, []


async def _fetch_single_cik_bundle(
    postgres: PostgresClient,
    raw_store: RawArtifactStore,
    sec: SecEdgarConnector,
    *,
    run_id: UUID,
    cik_10: str,
    mode: IngestionMode,
    backfill_filings: bool,
    ticker_entries: Sequence[SecTickerEntry],
) -> IssuerRawBundle:
    async with postgres.connection() as conn:
        prev_art = await RawArtifactRepository(conn).get_latest_raw_artifact(
            source="sec_edgar",
            artifact_type="submissions",
            entity_key=cik_10,
        )
        sync_state = await CrosswalkRepository(conn).get_issuer_sync_state(
            source="sec_edgar",
            cik=cik_10,
        )

    can_reuse_prev = prev_art is not None and raw_store.exists(prev_art.storage_uri)
    fetched = await sec.fetch_submissions(
        cik_10,
        etag=prev_art.http_etag if can_reuse_prev and prev_art else None,
        last_modified=prev_art.http_last_modified if can_reuse_prev and prev_art else None,
    )
    if fetched.not_modified and can_reuse_prev and prev_art is not None:
        sub_bytes = raw_store.get(prev_art.storage_uri)
        sub_sha = prev_art.content_sha256
    else:
        sub_bytes = fetched.payload
        _, sub_sha = await archive_raw_payload(
            postgres,
            raw_store,
            run_id=run_id,
            source="sec_edgar",
            artifact_type="submissions",
            entity_key=cik_10,
            payload=sub_bytes,
            http_etag=fetched.etag,
            http_last_modified=fetched.last_modified,
        )

    need_backfill = (
        backfill_filings
        or mode == IngestionMode.BOOTSTRAP
        or (sync_state is None)
        or (not sync_state.filings_backfilled)
    )
    archived_pages: list[tuple[str, bytes, str]] = []
    if need_backfill:
        sub_json = json.loads(sub_bytes.decode("utf-8"))
        files_meta = (sub_json.get("filings") or {}).get("files") or []
        for f_entry in files_meta:
            page_name = f_entry.get("name") if isinstance(f_entry, dict) else None
            if not page_name:
                continue
            page_fetched = await sec.fetch_submissions_page(str(page_name))
            _, page_sha = await archive_raw_payload(
                postgres,
                raw_store,
                run_id=run_id,
                source="sec_edgar",
                artifact_type="submissions_page",
                entity_key=f"{cik_10}:{page_name}",
                payload=page_fetched.payload,
                http_etag=page_fetched.etag,
                http_last_modified=page_fetched.last_modified,
            )
            archived_pages.append((str(page_name), page_fetched.payload, page_sha))

    return IssuerRawBundle(
        cik=cik_10,
        submissions_bytes=sub_bytes,
        submissions_sha256=sub_sha,
        paginated_pages=tuple(archived_pages),
        ticker_entries=tuple(ticker_entries),
        filings_backfilled=need_backfill,
    )


async def iter_live_http_batches(
    postgres: PostgresClient,
    raw_store: RawArtifactStore,
    sec: SecEdgarConnector,
    settings: IngestionSettings,
    *,
    run_id: UUID,
    target_ciks: Sequence[str],
    entries_by_cik: dict[str, list[SecTickerEntry]],
    mode: IngestionMode,
    backfill_filings: bool,
) -> AsyncIterator[tuple[list[IssuerRawBundle], list[QuarantineEvent]]]:
    """Fetch per-CIK SEC payloads concurrently in bounded batches with per-CIK fault isolation."""
    batch_size = settings.ingestion_batch_size
    semaphore = asyncio.Semaphore(settings.ingestion_max_concurrency)

    for start in range(0, len(target_ciks), batch_size):
        chunk_ciks = target_ciks[start : start + batch_size]

        async def _fetch_one(cik_10: str) -> IssuerRawBundle | QuarantineEvent:
            async with semaphore:
                try:
                    return await _fetch_single_cik_bundle(
                        postgres,
                        raw_store,
                        sec,
                        run_id=run_id,
                        cik_10=cik_10,
                        mode=mode,
                        backfill_filings=backfill_filings,
                        ticker_entries=entries_by_cik.get(cik_10, ()),
                    )
                except Exception as exc:
                    logger.exception("Failed fetching SEC submissions for CIK %s", cik_10)
                    return QuarantineEvent(
                        source="sec_edgar",
                        entity_key=cik_10,
                        stage=QuarantineStage.FETCH,
                        severity=QuarantineSeverity.ERROR,
                        failure_code="SEC_FETCH_FAILED",
                        detail=f"Failed fetching SEC submissions for CIK {cik_10}: {exc}",
                        payload_json={"cik": cik_10, "error_type": type(exc).__name__},
                    )

        results = await asyncio.gather(*(_fetch_one(cik_10) for cik_10 in chunk_ciks))
        bundles: list[IssuerRawBundle] = []
        fetch_failures: list[QuarantineEvent] = []
        for item in results:
            if isinstance(item, IssuerRawBundle):
                bundles.append(item)
            else:
                fetch_failures.append(item)
        yield bundles, fetch_failures
