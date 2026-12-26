"""Shared HTTP connector plumbing: rate limiter, retry/backoff, and BaseHttpConnector."""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import TypeVar

import aiohttp

logger = logging.getLogger(__name__)

T = TypeVar("T")

RETRYABLE_HTTP_STATUSES: frozenset[int] = frozenset({429, 500, 502, 503, 504})


@dataclass(frozen=True)
class FetchedPayload:
    """Raw unmodified HTTP payload and cache validators returned by an external connector."""

    payload: bytes
    content_type: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    not_modified: bool = False


class RetryableHttpError(Exception):
    """Transient HTTP error eligible for retry with optional Retry-After delay."""

    def __init__(
        self,
        status: int,
        message: str,
        *,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(f"HTTP {status}: {message}")
        self.status = status
        self.retry_after = retry_after


def parse_retry_after(header_value: str | None) -> float | None:
    """Parse an HTTP Retry-After header (delta-seconds or HTTP-date) into delay seconds."""
    if not header_value:
        return None
    stripped = header_value.strip()
    if not stripped:
        return None
    try:
        delay = float(stripped)
        return max(0.0, delay)
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(stripped)
        return max(0.0, dt.timestamp() - time.time())
    except (TypeError, ValueError):
        return None


class AsyncTokenBucket:
    """Coroutine-safe token bucket enforcing a smooth sustained request rate."""

    def __init__(
        self,
        rate_per_sec: float,
        *,
        capacity: float | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if rate_per_sec <= 0:
            raise ValueError("rate_per_sec must be > 0")
        self._rate = float(rate_per_sec)
        self._capacity = float(capacity) if capacity is not None else max(1.0, rate_per_sec)
        self._tokens = self._capacity
        self._clock = clock
        self._sleep = sleep
        self._last_refill = clock()
        self._lock = asyncio.Lock()

    async def acquire(self, tokens: float = 1.0) -> None:
        if tokens <= 0:
            return
        if tokens > self._capacity:
            raise ValueError(
                f"Requested tokens ({tokens}) exceed bucket capacity ({self._capacity})"
            )

        while True:
            async with self._lock:
                now = self._clock()
                elapsed = max(0.0, now - self._last_refill)
                self._tokens = min(self._capacity, self._tokens + elapsed * self._rate)
                self._last_refill = now
                if self._tokens >= tokens:
                    self._tokens -= tokens
                    return
                wait_seconds = (tokens - self._tokens) / self._rate
            await self._sleep(wait_seconds)


async def retry_with_backoff(
    operation: Callable[[], Awaitable[T]],
    *,
    max_retries: int = 5,
    base_delay: float = 0.5,
    max_delay: float = 30.0,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    rng: random.Random | None = None,
) -> T:
    """Execute an async operation with exponential backoff + full jitter on transient errors."""
    rand = rng or random.Random()
    attempt = 0
    while True:
        try:
            return await operation()
        except (RetryableHttpError, aiohttp.ClientError, TimeoutError) as exc:
            if attempt >= max_retries:
                raise
            retry_after = exc.retry_after if isinstance(exc, RetryableHttpError) else None
            if retry_after is not None:
                delay = min(max_delay, retry_after) + rand.uniform(0.0, 0.25)
            else:
                exp = min(max_delay, base_delay * (2**attempt))
                delay = rand.uniform(exp * 0.5, exp)
            attempt += 1
            logger.warning(
                "Transient request error (%s); retrying attempt %d/%d in %.2fs",
                exc,
                attempt,
                max_retries,
                delay,
            )
            await sleep(delay)


class BaseHttpConnector:
    """Shared lazy aiohttp session, rate limiter, status checking, and retry wrapper."""

    def __init__(
        self,
        *,
        timeout_seconds: float,
        max_retries: int,
        rate_limiter: AsyncTokenBucket,
        session: aiohttp.ClientSession | None = None,
        default_headers: dict[str, str] | None = None,
    ) -> None:
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._limiter = rate_limiter
        self._owns_session = session is None
        self._session = session
        self._default_headers = default_headers

    def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None:
            timeout = aiohttp.ClientTimeout(total=self._timeout_seconds)
            self._session = aiohttp.ClientSession(
                timeout=timeout,
                headers=self._default_headers,
            )
        return self._session

    async def close(self) -> None:
        if self._owns_session and self._session is not None:
            await self._session.close()
            self._session = None

    @staticmethod
    async def _raise_for_status(resp: aiohttp.ClientResponse) -> None:
        if resp.status in RETRYABLE_HTTP_STATUSES:
            retry_after = parse_retry_after(resp.headers.get("Retry-After"))
            body = await resp.text()
            raise RetryableHttpError(resp.status, body[:200], retry_after=retry_after)
        if resp.status >= 400:
            body = await resp.text()
            raise aiohttp.ClientResponseError(
                request_info=resp.request_info,
                history=resp.history,
                status=resp.status,
                message=body[:200],
                headers=resp.headers,
            )

    async def _with_retry(self, operation: Callable[[], Awaitable[T]]) -> T:
        return await retry_with_backoff(operation, max_retries=self._max_retries)
