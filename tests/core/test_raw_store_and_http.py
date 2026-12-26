"""Offline unit tests for sw.core config paths, hashing, RawArtifactStore, and HTTP utilities."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from sw.core.config import DEFAULT_ENV_FILE, PROJECT_ROOT
from sw.core.hashing import canonical_json_sha256
from sw.core.ingestion.http import (
    AsyncTokenBucket,
    RetryableHttpError,
    parse_retry_after,
    retry_with_backoff,
)
from sw.core.ingestion.persistence.schema import INGESTION_DDL_PATH
from sw.core.ingestion.raw_store.local import LocalRawArtifactStore
from sw.security_master.ingestion.persistence.schema import CORPORATE_ACTIONS_DDL_PATH


def test_project_root_and_ddl_paths_resolve_correctly() -> None:
    assert (PROJECT_ROOT / "pyproject.toml").is_file()
    assert DEFAULT_ENV_FILE == PROJECT_ROOT / "env" / ".env"
    assert INGESTION_DDL_PATH.is_file()
    assert CORPORATE_ACTIONS_DDL_PATH.is_file()


def test_canonical_json_sha256_determinism() -> None:
    assert canonical_json_sha256({"b": 2, "a": 1}) == canonical_json_sha256({"a": 1, "b": 2})
    assert canonical_json_sha256({"a": 1}) != canonical_json_sha256({"a": 2})


def test_local_raw_artifact_store_portable_uris_and_idempotency(tmp_path: Path) -> None:
    root_a = tmp_path / "container_app_data"
    store_a = LocalRawArtifactStore(root_a)
    payload = b'{"cik":"0000320193","name":"Apple Inc."}'

    a1 = store_a.put("sec_edgar", "submissions", payload)
    a2 = store_a.put("sec_edgar", "submissions", payload)
    assert a1 == a2
    assert a1.byte_size == len(payload)
    assert a1.storage_uri.startswith("local://sec_edgar/submissions/")
    assert str(root_a) not in a1.storage_uri
    assert store_a.exists(a1.storage_uri)
    assert store_a.get(a1.storage_uri) == payload

    # Relocate the directory (simulating Docker -> host mount path change) and read with same URI.
    root_b = tmp_path / "host_user_data"
    shutil.copytree(root_a, root_b)
    store_b = LocalRawArtifactStore(root_b)
    assert store_b.exists(a1.storage_uri)
    assert store_b.get(a1.storage_uri) == payload

    # Reject path traversal attempts in local:// URIs.
    with pytest.raises(ValueError, match="escapes raw store root"):
        store_b.exists("local://../../etc/passwd")


async def test_token_bucket_and_retry_after_backoff() -> None:
    now = 0.0
    sleeps: list[float] = []

    def fake_clock() -> float:
        return now

    async def fake_sleep(delay: float) -> None:
        nonlocal now
        sleeps.append(delay)
        now += delay

    bucket = AsyncTokenBucket(rate_per_sec=2.0, capacity=1.0, clock=fake_clock, sleep=fake_sleep)
    await bucket.acquire()  # immediate
    await bucket.acquire()  # waits 0.5s
    assert sleeps == [pytest.approx(0.5)]

    assert parse_retry_after("3.5") == pytest.approx(3.5)
    assert parse_retry_after(None) is None

    retry_sleeps: list[float] = []
    attempts = 0

    async def fake_retry_sleep(delay: float) -> None:
        retry_sleeps.append(delay)

    async def flaky() -> str:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            raise RetryableHttpError(429, "rate limited", retry_after=1.0)
        return "ok"

    result = await retry_with_backoff(flaky, max_retries=4, sleep=fake_retry_sleep)
    assert result == "ok"
    assert attempts == 3
    assert len(retry_sleeps) == 2
    assert all(1.0 <= s <= 1.25 for s in retry_sleeps)
