"""Offline deterministic replay loaders backed by RawArtifactStore and OpenFIGI DB cache."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import AsyncIterator, Sequence

from sw.core.database.postgres import PostgresClient
from sw.core.ingestion.persistence.artifact_repo import RawArtifactRepository
from sw.core.ingestion.persistence.records import RawArtifactRecord
from sw.core.ingestion.raw_store.base import RawArtifactStore
from sw.security_master.ingestion.models import IssuerRawBundle, SecTickerEntry
from sw.security_master.ingestion.normalization.openfigi_matcher import (
    OpenFigiLookupKey,
    OpenFigiLookupResult,
)
from sw.security_master.ingestion.normalization.sec_parser import parse_company_tickers_exchange
from sw.security_master.ingestion.persistence.openfigi_cache_repo import OpenFigiCacheRepository


async def load_replay_ticker_entries(
    postgres: PostgresClient,
    raw_store: RawArtifactStore,
) -> dict[str, list[SecTickerEntry]]:
    """Load the latest archived company_tickers_exchange snapshot from RawArtifactStore."""
    async with postgres.connection() as conn:
        tickers_art = await RawArtifactRepository(conn).get_latest_raw_artifact(
            source="sec_edgar",
            artifact_type="company_tickers_exchange",
            entity_key="all",
        )
    entries_by_cik: dict[str, list[SecTickerEntry]] = defaultdict(list)
    if tickers_art is not None and raw_store.exists(tickers_art.storage_uri):
        tickers_json = json.loads(raw_store.get(tickers_art.storage_uri).decode("utf-8"))
        for entry in parse_company_tickers_exchange(tickers_json):
            entries_by_cik[entry.cik].append(entry)
    return entries_by_cik


async def iter_replay_batches(
    postgres: PostgresClient,
    raw_store: RawArtifactStore,
    *,
    normalized_ciks: Sequence[str] | None,
    entries_by_cik: dict[str, list[SecTickerEntry]],
    batch_size: int,
) -> AsyncIterator[list[IssuerRawBundle]]:
    """Yield bounded batches of IssuerRawBundle lazily read from RawArtifactStore."""
    async with postgres.connection() as conn:
        artifact_repo = RawArtifactRepository(conn)
        sub_arts = await artifact_repo.list_latest_raw_artifacts_by_type(
            source="sec_edgar",
            artifact_type="submissions",
            entity_keys=normalized_ciks,
        )
        page_arts = await artifact_repo.list_latest_raw_artifacts_by_type(
            source="sec_edgar",
            artifact_type="submissions_page",
        )

    target_set = set(normalized_ciks) if normalized_ciks is not None else None
    page_meta_by_cik: dict[str, list[tuple[str, RawArtifactRecord]]] = defaultdict(list)
    for p_art in page_arts:
        if ":" not in p_art.entity_key:
            continue
        cik_10, page_name = p_art.entity_key.split(":", 1)
        if target_set is not None and cik_10 not in target_set:
            continue
        page_meta_by_cik[cik_10].append((page_name, p_art))

    batch: list[IssuerRawBundle] = []
    for s_art in sub_arts:
        if not raw_store.exists(s_art.storage_uri):
            continue
        cik_10 = s_art.entity_key
        pages: list[tuple[str, bytes, str]] = []
        for page_name, p_art in page_meta_by_cik.get(cik_10, ()):
            if raw_store.exists(p_art.storage_uri):
                pages.append((page_name, raw_store.get(p_art.storage_uri), p_art.content_sha256))
        batch.append(
            IssuerRawBundle(
                cik=cik_10,
                submissions_bytes=raw_store.get(s_art.storage_uri),
                submissions_sha256=s_art.content_sha256,
                paginated_pages=tuple(pages),
                ticker_entries=tuple(entries_by_cik.get(cik_10, ())),
                filings_backfilled=bool(pages),
            )
        )
        if len(batch) >= batch_size:
            yield batch
            batch = []

    if batch:
        yield batch


async def resolve_openfigi_from_cache_only(
    postgres: PostgresClient,
    keys: Sequence[OpenFigiLookupKey],
) -> tuple[dict[OpenFigiLookupKey, OpenFigiLookupResult], int]:
    """Resolve OpenFIGI lookup keys strictly from PostgreSQL cache with zero external API calls."""
    if not keys:
        return {}, 0
    unique_keys = list(dict.fromkeys(keys))
    async with postgres.connection() as conn:
        cached_map = await OpenFigiCacheRepository(conn).get_openfigi_cache_entries(
            [(k.id_type, k.id_value, k.exchange_filter) for k in unique_keys]
        )

    results: dict[OpenFigiLookupKey, OpenFigiLookupResult] = {}
    for key in unique_keys:
        entry = cached_map.get((key.id_type, key.id_value, key.exchange_filter))
        if entry is not None:
            results[key] = OpenFigiLookupResult(
                key=key,
                response_json=entry.response_json,
                response_sha256=entry.response_sha256,
                from_cache=True,
            )
    return results, len(results)
