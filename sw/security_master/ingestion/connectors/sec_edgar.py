"""Async HTTP connector for SEC EDGAR reference feeds and bulk submissions archives."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import aiohttp

from sw.core.ingestion.http import (
    RETRYABLE_HTTP_STATUSES,
    AsyncTokenBucket,
    BaseHttpConnector,
    FetchedPayload,
    RetryableHttpError,
    parse_retry_after,
)
from sw.security_master.ingestion.config import IngestionSettings
from sw.security_master.ingestion.normalization.cik import normalize_cik


class SecEdgarConnector(BaseHttpConnector):
    """Async HTTP connector for SEC EDGAR reference feeds and bulk submissions archives."""

    def __init__(
        self,
        settings: IngestionSettings,
        *,
        session: aiohttp.ClientSession | None = None,
        rate_limiter: AsyncTokenBucket | None = None,
    ) -> None:
        self._settings = settings
        super().__init__(
            timeout_seconds=settings.ingestion_http_timeout_seconds,
            max_retries=settings.ingestion_max_retries,
            rate_limiter=rate_limiter or AsyncTokenBucket(settings.sec_edgar_rate_limit_rps),
            session=session,
            default_headers={
                "User-Agent": settings.sec_edgar_user_agent,
                "Accept-Encoding": "gzip, deflate",
            },
        )

    @property
    def source_name(self) -> str:
        return "sec_edgar"

    async def _get_bytes(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> FetchedPayload:
        headers: dict[str, str] = {"User-Agent": self._settings.sec_edgar_user_agent}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified

        async def _once() -> FetchedPayload:
            await self._limiter.acquire()
            session = self._get_session()
            async with session.get(url, headers=headers) as resp:
                if resp.status == 304:
                    return FetchedPayload(
                        payload=b"",
                        etag=resp.headers.get("ETag") or etag,
                        last_modified=resp.headers.get("Last-Modified") or last_modified,
                        not_modified=True,
                    )
                await self._raise_for_status(resp)
                data = await resp.read()
                return FetchedPayload(
                    payload=data,
                    content_type=resp.headers.get("Content-Type"),
                    etag=resp.headers.get("ETag"),
                    last_modified=resp.headers.get("Last-Modified"),
                    not_modified=False,
                )

        return await self._with_retry(_once)

    async def fetch_company_tickers_exchange(
        self,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> FetchedPayload:
        url = (
            f"{self._settings.sec_edgar_files_base_url.rstrip('/')}"
            "/files/company_tickers_exchange.json"
        )
        return await self._get_bytes(url, etag=etag, last_modified=last_modified)

    async def fetch_submissions(
        self,
        cik: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> FetchedPayload:
        cik_10 = normalize_cik(cik)
        url = f"{self._settings.sec_edgar_base_url.rstrip('/')}/submissions/CIK{cik_10}.json"
        return await self._get_bytes(url, etag=etag, last_modified=last_modified)

    async def fetch_submissions_page(
        self,
        filename: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> FetchedPayload:
        clean_name = Path(filename).name
        url = f"{self._settings.sec_edgar_base_url.rstrip('/')}/submissions/{clean_name}"
        return await self._get_bytes(url, etag=etag, last_modified=last_modified)

    async def download_submissions_zip(
        self,
        dest_path: Path | str,
        *,
        chunk_size: int = 1024 * 1024,
    ) -> Path:
        """Stream SEC bulk submissions.zip directly to disk to keep memory bounded."""
        target = Path(dest_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        url = (
            f"{self._settings.sec_edgar_files_base_url.rstrip('/')}"
            "/Archives/edgar/daily-index/bulkdata/submissions.zip"
        )
        headers: dict[str, Any] = {"User-Agent": self._settings.sec_edgar_user_agent}

        async def _once() -> Path:
            await self._limiter.acquire()
            session = self._get_session()
            timeout = aiohttp.ClientTimeout(
                total=max(600.0, self._settings.ingestion_http_timeout_seconds)
            )
            async with session.get(url, headers=headers, timeout=timeout) as resp:
                if resp.status in RETRYABLE_HTTP_STATUSES:
                    retry_after = parse_retry_after(resp.headers.get("Retry-After"))
                    raise RetryableHttpError(
                        resp.status,
                        "bulk submissions.zip transient error",
                        retry_after=retry_after,
                    )
                resp.raise_for_status()
                tmp_path = target.with_suffix(target.suffix + ".part")
                with tmp_path.open("wb") as handle:
                    async for chunk in resp.content.iter_chunked(chunk_size):
                        handle.write(chunk)
                tmp_path.replace(target)
                return target

        return await self._with_retry(_once)
