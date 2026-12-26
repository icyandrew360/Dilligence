"""OpenFIGI batch resolution coordinator wiring DB cache, raw archival, and connector calls."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from sw.core.database.postgres import PostgresClient
from sw.core.ingestion.raw_store import RawArtifactStore, archive_raw_payload
from sw.security_master.ingestion.connectors.openfigi import OpenFigiConnector
from sw.security_master.ingestion.metrics import RunMetrics
from sw.security_master.ingestion.models import IssuerRawBundle, SecTickerEntry
from sw.security_master.ingestion.normalization.assembler import (
    extract_fallback_ticker_entries_from_submissions,
)
from sw.security_master.ingestion.normalization.openfigi_matcher import (
    OpenFigiLookupKey,
    OpenFigiLookupResult,
    lookup_key_for_ticker_entry,
)
from sw.security_master.ingestion.pipelines.replay_source import (
    resolve_openfigi_from_cache_only,
)
from sw.security_master.ingestion.storage.openfigi_cache_repo import OpenFigiCacheRepository


def collect_batch_ticker_entries(bundles: Sequence[IssuerRawBundle]) -> list[SecTickerEntry]:
    """Collect explicit or submissions-fallback ticker entries across a batch of bundles."""
    all_entries: list[SecTickerEntry] = []
    for bundle in bundles:
        if bundle.ticker_entries:
            all_entries.extend(bundle.ticker_entries)
            continue
        try:
            sub_json = json.loads(bundle.submissions_bytes.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            # Defer corrupt JSON errors to per-issuer processing so fault isolation quarantines them.
            continue
        if isinstance(sub_json, dict):
            all_entries.extend(
                extract_fallback_ticker_entries_from_submissions(bundle.cik, sub_json)
            )
    return all_entries


class OpenFigiResolutionCoordinator:
    """Resolves OpenFIGI lookup keys across PostgreSQL cache, raw archival, and HTTP connector."""

    def __init__(
        self,
        postgres: PostgresClient,
        raw_store: RawArtifactStore,
        connector: OpenFigiConnector,
    ) -> None:
        self._postgres = postgres
        self._raw_store = raw_store
        self._connector = connector

    async def resolve_for_bundles(
        self,
        *,
        run_id: UUID,
        bundles: Sequence[IssuerRawBundle],
        metrics: RunMetrics,
        cache_only: bool = False,
    ) -> dict[OpenFigiLookupKey, OpenFigiLookupResult]:
        """Collect ticker entries across ``bundles`` and resolve their OpenFIGI mappings."""
        entries = collect_batch_ticker_entries(bundles)
        return await self.resolve_for_entries(
            run_id=run_id,
            entries=entries,
            metrics=metrics,
            cache_only=cache_only,
        )

    async def resolve_for_entries(
        self,
        *,
        run_id: UUID,
        entries: Sequence[SecTickerEntry],
        metrics: RunMetrics,
        cache_only: bool = False,
    ) -> dict[OpenFigiLookupKey, OpenFigiLookupResult]:
        """Resolve OpenFIGI mappings for ``entries`` using cache-only or live connector mode."""
        lookup_keys = [lookup_key_for_ticker_entry(entry) for entry in entries]
        if not lookup_keys:
            return {}

        if cache_only:
            cached_results, cache_hits = await resolve_openfigi_from_cache_only(
                self._postgres, lookup_keys
            )
            metrics.openfigi_cache_hits += cache_hits
            return cached_results

        async def _cache_lookup(keys: Sequence[OpenFigiLookupKey]):
            tuples = [(k.id_type, k.id_value, k.exchange_filter) for k in keys]
            async with self._postgres.connection() as conn:
                return await OpenFigiCacheRepository(conn).get_openfigi_cache_entries(tuples)

        async def _cache_save(
            rows: Sequence[tuple[OpenFigiLookupKey, dict[str, Any], str, UUID | None]],
        ) -> None:
            db_rows = [
                (k.id_type, k.id_value, k.exchange_filter, resp_json, resp_sha, art_id)
                for k, resp_json, resp_sha, art_id in rows
            ]
            async with self._postgres.connection() as conn, conn.transaction():
                await OpenFigiCacheRepository(conn).upsert_openfigi_cache_entries(db_rows)

        async def _archive_batch(raw_bytes: bytes, batch_key: str) -> UUID | None:
            art_id, _ = await archive_raw_payload(
                self._postgres,
                self._raw_store,
                run_id=run_id,
                source="openfigi",
                artifact_type="figi_mapping_batch",
                entity_key=batch_key,
                payload=raw_bytes,
            )
            return art_id

        results, cache_hits, api_requests = await self._connector.resolve_batch(
            lookup_keys,
            cache_lookup=_cache_lookup,
            cache_save=_cache_save,
            archive_batch=_archive_batch,
        )
        metrics.openfigi_cache_hits += cache_hits
        metrics.openfigi_api_requests += api_requests
        return results
