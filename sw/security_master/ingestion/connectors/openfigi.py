"""Async OpenFIGI /v3/mapping HTTP connector with per-item micro-batch caching."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import aiohttp

from sw.core.hashing import canonical_json_sha256
from sw.core.ingestion.http import AsyncTokenBucket, BaseHttpConnector
from sw.security_master.ingestion.config import IngestionSettings
from sw.security_master.ingestion.normalization.openfigi_matcher import (
    OpenFigiLookupKey,
    OpenFigiLookupResult,
)
from sw.security_master.ingestion.persistence.records import OpenFigiCacheEntry

BatchArchiveCallback = Callable[[bytes, str], Awaitable[UUID | None]]
CacheLookupCallback = Callable[
    [Sequence[OpenFigiLookupKey]],
    Awaitable[dict[tuple[str, str, str], OpenFigiCacheEntry]],
]
CacheSaveCallback = Callable[
    [Sequence[tuple[OpenFigiLookupKey, dict[str, Any], str, UUID | None]]],
    Awaitable[None],
]


class OpenFigiConnector(BaseHttpConnector):
    """Micro-batched OpenFIGI /v3/mapping client with key-aware throttling & per-item cache."""

    def __init__(
        self,
        settings: IngestionSettings,
        *,
        session: aiohttp.ClientSession | None = None,
        rate_limiter: AsyncTokenBucket | None = None,
    ) -> None:
        self._settings = settings
        limiter = rate_limiter or AsyncTokenBucket(
            settings.openfigi_rate_limit_rps,
            capacity=max(1.0, settings.openfigi_rate_limit_rps),
        )
        super().__init__(
            timeout_seconds=settings.ingestion_http_timeout_seconds,
            max_retries=settings.ingestion_max_retries,
            rate_limiter=limiter,
            session=session,
        )

    @property
    def source_name(self) -> str:
        return "openfigi"

    @property
    def batch_size(self) -> int:
        return self._settings.openfigi_batch_size

    async def _post_mapping_batch(
        self,
        jobs: list[dict[str, str]],
    ) -> tuple[list[dict[str, Any]], bytes]:
        url = f"{self._settings.openfigi_base_url.rstrip('/')}/mapping"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        api_key = (self._settings.openfigi_api_key or "").strip()
        if api_key:
            headers["X-OPENFIGI-APIKEY"] = api_key

        async def _once() -> tuple[list[dict[str, Any]], bytes]:
            await self._limiter.acquire()
            session = self._get_session()
            async with session.post(url, json=jobs, headers=headers) as resp:
                await self._raise_for_status(resp)
                raw_bytes = await resp.read()
                parsed = json.loads(raw_bytes.decode("utf-8"))
                if not isinstance(parsed, list):
                    raise TypeError(
                        f"Expected list response from OpenFIGI, got {type(parsed).__name__}"
                    )
                return parsed, raw_bytes

        return await self._with_retry(_once)

    def _is_cache_entry_fresh(self, entry: OpenFigiCacheEntry, *, now: datetime) -> bool:
        ttl_days = self._settings.openfigi_cache_ttl_days
        if ttl_days is None:
            return True
        if ttl_days == 0:
            return False
        return entry.fetched_at >= (now - timedelta(days=ttl_days))

    async def resolve_batch(
        self,
        keys: Sequence[OpenFigiLookupKey],
        *,
        cache_lookup: CacheLookupCallback | None = None,
        cache_save: CacheSaveCallback | None = None,
        archive_batch: BatchArchiveCallback | None = None,
        now: datetime | None = None,
    ) -> tuple[dict[OpenFigiLookupKey, OpenFigiLookupResult], int, int]:
        """Resolve lookup keys using per-item cache first, micro-batching only uncached items.

        Returns ``(results_by_key, cache_hits, api_requests)``.
        """
        if not keys:
            return {}, 0, 0

        unique_keys: list[OpenFigiLookupKey] = list(dict.fromkeys(keys))
        results: dict[OpenFigiLookupKey, OpenFigiLookupResult] = {}
        missing_keys: list[OpenFigiLookupKey] = []

        current_time = now or datetime.now(UTC)

        cached_map: dict[tuple[str, str, str], OpenFigiCacheEntry] = {}
        if cache_lookup is not None and self._settings.openfigi_cache_ttl_days != 0:
            cached_map = await cache_lookup(unique_keys)

        cache_hits = 0
        for key in unique_keys:
            entry = cached_map.get((key.id_type, key.id_value, key.exchange_filter))
            if entry is not None and self._is_cache_entry_fresh(entry, now=current_time):
                results[key] = OpenFigiLookupResult(
                    key=key,
                    response_json=entry.response_json,
                    response_sha256=entry.response_sha256,
                    from_cache=True,
                )
                cache_hits += 1
            else:
                missing_keys.append(key)

        api_requests = 0
        chunk_size = self.batch_size
        for start in range(0, len(missing_keys), chunk_size):
            chunk = missing_keys[start : start + chunk_size]
            jobs = [k.to_mapping_job() for k in chunk]
            batch_entity_key = canonical_json_sha256(jobs)[:32]
            responses, raw_bytes = await self._post_mapping_batch(jobs)
            api_requests += 1

            artifact_id: UUID | None = None
            if archive_batch is not None:
                artifact_id = await archive_batch(raw_bytes, batch_entity_key)

            to_cache: list[tuple[OpenFigiLookupKey, dict[str, Any], str, UUID | None]] = []
            for key, resp_item in zip(chunk, responses, strict=False):
                item_dict = (
                    resp_item if isinstance(resp_item, dict) else {"error": "invalid_response"}
                )
                item_sha = canonical_json_sha256(item_dict)
                results[key] = OpenFigiLookupResult(
                    key=key,
                    response_json=item_dict,
                    response_sha256=item_sha,
                    from_cache=False,
                )
                to_cache.append((key, item_dict, item_sha, artifact_id))

            if cache_save is not None and to_cache:
                await cache_save(to_cache)

        return results, cache_hits, api_requests
