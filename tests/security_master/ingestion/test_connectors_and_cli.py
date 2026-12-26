"""Offline unit tests for submissions.zip, OpenFIGI matching/connector, and ingestion CLI."""

from __future__ import annotations

import json
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from sw.core.hashing import canonical_json_sha256
from sw.security_master.ingestion.__main__ import _parse_ciks, build_parser
from sw.security_master.ingestion.config import IngestionSettings
from sw.security_master.ingestion.connectors.openfigi import OpenFigiConnector
from sw.security_master.ingestion.connectors.sec_zip import (
    group_submissions_zip_members,
    iter_submissions_zip_grouped,
)
from sw.security_master.ingestion.normalization.openfigi_matcher import (
    OpenFigiLookupKey,
    build_openfigi_lookup_key,
    select_best_openfigi_match,
)
from sw.security_master.ingestion.persistence.records import OpenFigiCacheEntry


def test_submissions_zip_filtering_and_primary_first_grouping(tmp_path: Path) -> None:
    zip_path = tmp_path / "submissions.zip"
    # Intentionally write paginated member BEFORE primary member and include non-target CIK.
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("CIK0000320193-submissions-002.json", '{"page": 2}')
        zf.writestr("CIK0000320193-submissions-001.json", '{"page": 1}')
        zf.writestr("CIK0009999999.json", '{"cik": "0009999999"}')
        zf.writestr("CIK0000320193.json", '{"cik": "0000320193"}')
        zf.writestr("README.txt", "ignored")

    groups = group_submissions_zip_members(
        [
            "CIK0000320193-submissions-002.json",
            "CIK0000320193-submissions-001.json",
            "CIK0009999999.json",
            "CIK0000320193.json",
        ],
        target_ciks={"320193"},
    )
    assert len(groups) == 1
    assert groups[0].cik == "0000320193"
    assert groups[0].primary_member == "CIK0000320193.json"
    assert groups[0].paginated_members == (
        "CIK0000320193-submissions-001.json",
        "CIK0000320193-submissions-002.json",
    )

    bundles = list(iter_submissions_zip_grouped(zip_path, target_ciks={"0000320193"}))
    assert len(bundles) == 1
    assert json.loads(bundles[0].primary_bytes)["cik"] == "0000320193"
    assert [name for name, _ in bundles[0].paginated_pages] == [
        "CIK0000320193-submissions-001.json",
        "CIK0000320193-submissions-002.json",
    ]


def test_openfigi_lookup_key_and_best_match_selection() -> None:
    nyse_key = build_openfigi_lookup_key("BRK-B", "XNYS")
    assert nyse_key.id_value == "BRK/B"
    assert nyse_key.exch_code == "UN"
    assert nyse_key.exchange_filter == "exch:UN"

    nasdaq_key = build_openfigi_lookup_key("AAPL", "XNAS")
    assert nasdaq_key.id_value == "AAPL"
    assert nasdaq_key.exch_code is None
    assert nasdaq_key.exchange_filter == "market:Equity"

    # Must ignore composite exchCode='US' and foreign exchanges, picking Nasdaq UW venue.
    resp = {
        "data": [
            {
                "figi": "BBG000B9XRY4",
                "compositeFIGI": "BBG000B9XRY4",
                "shareClassFIGI": "BBG001S5N8V8",
                "ticker": "AAPL",
                "name": "APPLE INC",
                "exchCode": "US",
                "securityType": "Common Stock",
            },
            {
                "figi": "BBG000B9Y5X2",
                "compositeFIGI": "BBG000B9XRY4",
                "shareClassFIGI": "BBG001S5N8V8",
                "ticker": "AAPL",
                "name": "APPLE INC",
                "exchCode": "UW",
                "securityType": "Common Stock",
            },
            {
                "figi": "BBG999999999",
                "compositeFIGI": "BBG999999998",
                "shareClassFIGI": "BBG001S5N8V8",
                "ticker": "AAPL",
                "name": "APPLE INC",
                "exchCode": "GR",
                "securityType": "Common Stock",
            },
        ]
    }
    best = select_best_openfigi_match(
        resp,
        expected_ticker="AAPL",
        target_operating_mic="XNAS",
        issuer_legal_name="Apple Inc.",
    )
    assert best is not None
    assert best["figi"] == "BBG000B9Y5X2"
    assert best["exchCode"] == "UW"


async def test_openfigi_connector_batch_sizing_cache_reuse_and_ttl_semantics() -> None:
    no_key_settings = IngestionSettings(openfigi_api_key=None)
    with_key_settings = IngestionSettings(openfigi_api_key="test-key-123")
    assert no_key_settings.openfigi_batch_size == 10
    assert with_key_settings.openfigi_batch_size == 100

    cache_store: dict[tuple[str, str, str], OpenFigiCacheEntry] = {}
    posted_batches: list[list[dict[str, str]]] = []
    now = datetime(2025, 6, 1, 12, 0, tzinfo=UTC)

    class StubOpenFigiConnector(OpenFigiConnector):
        async def _post_mapping_batch(
            self, jobs: list[dict[str, str]]
        ) -> tuple[list[dict[str, Any]], bytes]:
            posted_batches.append(jobs)
            resp = [
                {"data": [{"ticker": j["idValue"], "figi": f"BBG_{j['idValue']}"}]} for j in jobs
            ]
            return resp, json.dumps(resp).encode("utf-8")

    async def cache_lookup(
        keys: list[OpenFigiLookupKey],
    ) -> dict[tuple[str, str, str], OpenFigiCacheEntry]:
        return {
            (k.id_type, k.id_value, k.exchange_filter): cache_store[
                (k.id_type, k.id_value, k.exchange_filter)
            ]
            for k in keys
            if (k.id_type, k.id_value, k.exchange_filter) in cache_store
        }

    async def cache_save(rows: list[Any]) -> None:
        for key, resp_json, resp_sha, art_id in rows:
            cache_store[(key.id_type, key.id_value, key.exchange_filter)] = OpenFigiCacheEntry(
                id_type=key.id_type,
                id_value=key.id_value,
                exchange_filter=key.exchange_filter,
                response_json=resp_json,
                response_sha256=resp_sha,
                raw_artifact_id=art_id,
                fetched_at=now,
            )

    async def archive_batch(_raw: bytes, _key: str):
        return uuid4()

    # 12 tickers with no-key connector -> 2 batches (10 + 2).
    keys_12 = [build_openfigi_lookup_key(f"T{i:02d}", "XNYS") for i in range(12)]
    conn_no_key = StubOpenFigiConnector(no_key_settings)
    res1, hits1, reqs1 = await conn_no_key.resolve_batch(
        keys_12,
        cache_lookup=cache_lookup,
        cache_save=cache_save,
        archive_batch=archive_batch,
        now=now,
    )
    assert len(res1) == 12
    assert hits1 == 0
    assert reqs1 == 2
    assert [len(b) for b in posted_batches] == [10, 2]

    # Re-run a 3-ticker subset with a DIFFERENT batch size (with-key=100) -> 100% cache hit!
    conn_with_key = StubOpenFigiConnector(with_key_settings)
    res2, hits2, reqs2 = await conn_with_key.resolve_batch(
        keys_12[:3],
        cache_lookup=cache_lookup,
        cache_save=cache_save,
        archive_batch=archive_batch,
        now=now + timedelta(days=5),
    )
    assert len(res2) == 3
    assert hits2 == 3
    assert reqs2 == 0
    assert all(r.from_cache for r in res2.values())

    # TTL=0 means ALWAYS STALE (force refresh), never "infinite cache"!
    conn_ttl_zero = StubOpenFigiConnector(IngestionSettings(openfigi_cache_ttl_days=0))
    res3, hits3, reqs3 = await conn_ttl_zero.resolve_batch(
        keys_12[:2],
        cache_lookup=cache_lookup,
        cache_save=cache_save,
        archive_batch=archive_batch,
        now=now,
    )
    assert hits3 == 0
    assert reqs3 == 1
    assert all(not r.from_cache for r in res3.values())

    # TTL=None means cache NEVER expires even years later.
    conn_ttl_none = StubOpenFigiConnector(IngestionSettings(openfigi_cache_ttl_days=None))
    res4, hits4, reqs4 = await conn_ttl_none.resolve_batch(
        keys_12[:2],
        cache_lookup=cache_lookup,
        cache_save=cache_save,
        archive_batch=archive_batch,
        now=now + timedelta(days=3650),
    )
    assert hits4 == 2
    assert reqs4 == 0
    assert all(r.from_cache for r in res4.values())

    # Positive TTL expires entries older than N days.
    conn_ttl_short = StubOpenFigiConnector(IngestionSettings(openfigi_cache_ttl_days=7))
    _, hits5, reqs5 = await conn_ttl_short.resolve_batch(
        keys_12[:1],
        cache_lookup=cache_lookup,
        cache_save=cache_save,
        archive_batch=archive_batch,
        now=now + timedelta(days=8),
    )
    assert hits5 == 0
    assert reqs5 == 1
    assert canonical_json_sha256({"a": 1}) == canonical_json_sha256({"a": 1})


def test_cli_build_parser_and_parse_ciks() -> None:
    parser = build_parser()

    args_boot = parser.parse_args(
        [
            "--log-level",
            "DEBUG",
            "bootstrap",
            "--ciks",
            "320193, 0001652044",
            "--as-of",
            "2025-01-15",
            "--zip-path",
            "/tmp/submissions.zip",
            "--limit",
            "5",
            "--skip-openfigi",
            "--force-reprocess",
            "--all-forms",
            "--require-accepted-at",
            "--ensure-schema",
        ]
    )
    assert args_boot.log_level == "DEBUG"
    assert args_boot.command == "bootstrap"
    assert _parse_ciks(args_boot.ciks) == ["320193", "0001652044"]
    assert args_boot.as_of == "2025-01-15"
    assert args_boot.zip_path == Path("/tmp/submissions.zip")
    assert args_boot.limit == 5
    assert args_boot.skip_openfigi is True
    assert args_boot.force_reprocess is True
    assert args_boot.all_forms is True
    assert args_boot.require_accepted_at is True
    assert args_boot.ensure_schema is True

    args_sync = parser.parse_args(["sync", "--backfill-filings", "--limit", "20"])
    assert args_sync.command == "sync"
    assert args_sync.backfill_filings is True
    assert args_sync.limit == 20
    assert args_sync.skip_openfigi is False

    args_replay = parser.parse_args(["replay", "--ciks", "320193"])
    assert args_replay.command == "replay"
    assert _parse_ciks(args_replay.ciks) == ["320193"]

    args_status = parser.parse_args(["status", "--limit", "25"])
    assert args_status.command == "status"
    assert args_status.limit == 25

    assert _parse_ciks(None) is None
    assert _parse_ciks(" , ") is None
