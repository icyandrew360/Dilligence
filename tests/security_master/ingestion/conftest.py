"""Shared fixtures, synthetic namespace, cleanup, and snapshot helpers for ingestion tests."""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest_asyncio

from sw.core.config import Settings
from sw.core.database.postgres import PostgresClient
from sw.core.hashing import canonical_json_sha256
from sw.core.ingestion.raw_store.local import LocalRawArtifactStore
from sw.security_master.ingestion.config import IngestionSettings
from sw.security_master.ingestion.models import IssuerRawBundle, SecTickerEntry
from sw.security_master.ingestion.normalization.openfigi_matcher import (
    OpenFigiLookupKey,
    OpenFigiLookupResult,
    build_openfigi_lookup_key,
)
from sw.security_master.ingestion.pipeline.orchestrator import ReferenceIngestionOrchestrator


def make_bundle(
    *,
    cik: str,
    submissions: dict[str, Any],
    ticker_entries: list[SecTickerEntry],
    paginated_pages: list[tuple[str, dict[str, Any]]] | None = None,
    filings_backfilled: bool = True,
) -> IssuerRawBundle:
    raw = json.dumps(submissions, sort_keys=True).encode("utf-8")
    sha = hashlib.sha256(raw).hexdigest()
    pages: list[tuple[str, bytes, str]] = []
    for name, payload in paginated_pages or []:
        p_raw = json.dumps(payload, sort_keys=True).encode("utf-8")
        pages.append((name, p_raw, hashlib.sha256(p_raw).hexdigest()))
    return IssuerRawBundle(
        cik=cik,
        submissions_bytes=raw,
        submissions_sha256=sha,
        paginated_pages=tuple(pages),
        ticker_entries=tuple(ticker_entries),
        filings_backfilled=filings_backfilled,
    )


def openfigi_result(
    sec_ticker: str,
    operating_mic: str | None,
    data_items: list[dict[str, Any]],
) -> tuple[OpenFigiLookupKey, OpenFigiLookupResult]:
    key = build_openfigi_lookup_key(sec_ticker, operating_mic)
    resp = {"data": data_items}
    return key, OpenFigiLookupResult(
        key=key,
        response_json=resp,
        response_sha256=canonical_json_sha256(resp),
        from_cache=True,
    )


class SyntheticNamespace:
    """Collision-free synthetic identifiers + tracking for automatic cleanup of DB rows."""

    def __init__(self) -> None:
        self.tag = uuid4().hex[:5].upper()
        self._seq = 0
        self.ciks: list[str] = []
        self.tickers: list[str] = []

    def next_cik(self) -> str:
        self._seq += 1
        base = (int(self.tag, 16) + self._seq * 17) % 80_000_000
        cik = f"98{base:08d}"
        self.ciks.append(cik)
        return cik

    def ticker(self, stem: str) -> str:
        val = f"{stem}{self.tag}"
        self.tickers.append(val)
        return val

    def figi(self, stem: str) -> str:
        return f"BBG{self.tag}{stem}"

    def accession(self, cik: str, suffix: str) -> str:
        return f"{cik}-24-{suffix}"


async def cleanup_test_ciks(
    postgres: PostgresClient,
    ciks: list[str],
    run_ids: list[Any],
    tickers: list[str] | None = None,
) -> None:
    if not ciks and not run_ids and not tickers:
        return
    async with postgres.connection() as conn, conn.transaction(), conn.cursor() as cur:
        issuer_ids: list[Any] = []
        if ciks:
            await cur.execute(
                """
                SELECT DISTINCT issuer_id FROM reference.issuer_history
                WHERE cik = ANY(%s::text[])
                UNION
                SELECT DISTINCT internal_id FROM ingestion.source_entity_map
                WHERE entity_type = 'issuer' AND external_key = ANY(%s::text[])
                """,
                (ciks, ciks),
            )
            issuer_ids = [r[0] for r in await cur.fetchall()]

        if issuer_ids:
            await cur.execute(
                "DELETE FROM reference.filing WHERE issuer_id = ANY(%s::uuid[])",
                (issuer_ids,),
            )
            await cur.execute(
                """
                DELETE FROM reference.listing_identifier
                WHERE listing_id IN (
                    SELECT l.listing_id FROM reference.listing l
                    JOIN reference.instrument i ON i.instrument_id = l.instrument_id
                    WHERE i.issuer_id = ANY(%s::uuid[])
                )
                """,
                (issuer_ids,),
            )
            await cur.execute(
                """
                DELETE FROM reference.listing_ticker
                WHERE listing_id IN (
                    SELECT l.listing_id FROM reference.listing l
                    JOIN reference.instrument i ON i.instrument_id = l.instrument_id
                    WHERE i.issuer_id = ANY(%s::uuid[])
                )
                """,
                (issuer_ids,),
            )
            await cur.execute(
                """
                DELETE FROM reference.listing
                WHERE instrument_id IN (
                    SELECT instrument_id FROM reference.instrument
                    WHERE issuer_id = ANY(%s::uuid[])
                )
                """,
                (issuer_ids,),
            )
            await cur.execute(
                """
                DELETE FROM reference.security_identifier
                WHERE instrument_id IN (
                    SELECT instrument_id FROM reference.instrument
                    WHERE issuer_id = ANY(%s::uuid[])
                )
                """,
                (issuer_ids,),
            )
            await cur.execute(
                """
                DELETE FROM reference.instrument_lineage
                WHERE predecessor_instrument_id IN (
                    SELECT instrument_id FROM reference.instrument
                    WHERE issuer_id = ANY(%s::uuid[])
                )
                   OR successor_instrument_id IN (
                    SELECT instrument_id FROM reference.instrument
                    WHERE issuer_id = ANY(%s::uuid[])
                )
                """,
                (issuer_ids, issuer_ids),
            )
            await cur.execute(
                """
                DELETE FROM ingestion.corporate_action_event
                WHERE event_id IN (
                    SELECT ae.event_id
                    FROM ingestion.corporate_action_affected_entity ae
                    WHERE (ae.entity_type = 'issuer' AND ae.entity_id = ANY(%s::uuid[]))
                       OR (ae.entity_type = 'instrument' AND ae.entity_id IN (
                           SELECT instrument_id FROM reference.instrument
                           WHERE issuer_id = ANY(%s::uuid[])
                       ))
                       OR (ae.entity_type = 'listing' AND ae.entity_id IN (
                           SELECT l.listing_id FROM reference.listing l
                           JOIN reference.instrument i ON i.instrument_id = l.instrument_id
                           WHERE i.issuer_id = ANY(%s::uuid[])
                       ))
                )
                """,
                (issuer_ids, issuer_ids, issuer_ids),
            )
            await cur.execute(
                """
                DELETE FROM ingestion.source_entity_map
                WHERE (entity_type = 'issuer' AND internal_id = ANY(%s::uuid[]))
                   OR (entity_type = 'instrument' AND internal_id IN (
                       SELECT instrument_id FROM reference.instrument
                       WHERE issuer_id = ANY(%s::uuid[])
                   ))
                   OR (entity_type = 'listing' AND internal_id IN (
                       SELECT l.listing_id FROM reference.listing l
                       JOIN reference.instrument i ON i.instrument_id = l.instrument_id
                       WHERE i.issuer_id = ANY(%s::uuid[])
                   ))
                """,
                (issuer_ids, issuer_ids, issuer_ids),
            )
            await cur.execute(
                "DELETE FROM reference.instrument WHERE issuer_id = ANY(%s::uuid[])",
                (issuer_ids,),
            )
            await cur.execute(
                "DELETE FROM reference.issuer_history WHERE issuer_id = ANY(%s::uuid[])",
                (issuer_ids,),
            )
            await cur.execute(
                "DELETE FROM reference.issuer WHERE issuer_id = ANY(%s::uuid[])",
                (issuer_ids,),
            )

        if ciks:
            await cur.execute(
                "DELETE FROM ingestion.issuer_sync_state WHERE cik = ANY(%s::text[])",
                (ciks,),
            )
        if tickers:
            await cur.execute(
                "DELETE FROM ingestion.openfigi_mapping_cache WHERE id_value = ANY(%s::text[])",
                (tickers,),
            )
        if run_ids:
            await cur.execute(
                """
                DELETE FROM ingestion.openfigi_mapping_cache
                WHERE raw_artifact_id IN (
                    SELECT artifact_id FROM ingestion.raw_artifact WHERE run_id = ANY(%s::uuid[])
                )
                """,
                (run_ids,),
            )
            await cur.execute(
                "DELETE FROM ingestion.corporate_action_event WHERE run_id = ANY(%s::uuid[])",
                (run_ids,),
            )
            await cur.execute(
                "DELETE FROM ingestion.quarantine_record WHERE run_id = ANY(%s::uuid[])",
                (run_ids,),
            )
            await cur.execute(
                "DELETE FROM ingestion.raw_artifact WHERE run_id = ANY(%s::uuid[])",
                (run_ids,),
            )
            await cur.execute(
                "DELETE FROM ingestion.ingestion_run WHERE run_id = ANY(%s::uuid[])",
                (run_ids,),
            )


async def snapshot_updated_at(
    postgres: PostgresClient,
    ciks: list[str],
) -> dict[str, dict[str, datetime]]:
    """Capture every row's updated_at across reference.* + source_entity_map for target CIKs."""
    async with postgres.connection() as conn, conn.cursor() as cur:
        await cur.execute(
            "SELECT DISTINCT issuer_id FROM reference.issuer_history WHERE cik = ANY(%s::text[])",
            (ciks,),
        )
        issuer_ids = [r[0] for r in await cur.fetchall()]
        snap: dict[str, dict[str, datetime]] = {}

        queries = {
            "issuer": (
                "SELECT issuer_id::text, updated_at FROM reference.issuer "
                "WHERE issuer_id = ANY(%s::uuid[])"
            ),
            "issuer_history": (
                "SELECT issuer_history_id::text, updated_at FROM reference.issuer_history "
                "WHERE issuer_id = ANY(%s::uuid[])"
            ),
            "instrument": (
                "SELECT instrument_id::text, updated_at FROM reference.instrument "
                "WHERE issuer_id = ANY(%s::uuid[])"
            ),
            "listing": (
                "SELECT l.listing_id::text, l.updated_at FROM reference.listing l "
                "JOIN reference.instrument i ON i.instrument_id = l.instrument_id "
                "WHERE i.issuer_id = ANY(%s::uuid[])"
            ),
            "listing_ticker": (
                "SELECT lt.listing_ticker_id::text, lt.updated_at FROM reference.listing_ticker lt "
                "JOIN reference.listing l ON l.listing_id = lt.listing_id "
                "JOIN reference.instrument i ON i.instrument_id = l.instrument_id "
                "WHERE i.issuer_id = ANY(%s::uuid[])"
            ),
            "security_identifier": (
                "SELECT si.identifier_id::text, si.updated_at FROM reference.security_identifier si "
                "JOIN reference.instrument i ON i.instrument_id = si.instrument_id "
                "WHERE i.issuer_id = ANY(%s::uuid[])"
            ),
            "listing_identifier": (
                "SELECT li.listing_identifier_id::text, li.updated_at FROM reference.listing_identifier li "
                "JOIN reference.listing l ON l.listing_id = li.listing_id "
                "JOIN reference.instrument i ON i.instrument_id = l.instrument_id "
                "WHERE i.issuer_id = ANY(%s::uuid[])"
            ),
            "filing": (
                "SELECT filing_id::text, updated_at FROM reference.filing "
                "WHERE issuer_id = ANY(%s::uuid[])"
            ),
        }
        for table, sql_text in queries.items():
            await cur.execute(sql_text, (issuer_ids,))
            snap[table] = {row[0]: row[1] for row in await cur.fetchall()}

        await cur.execute(
            """
            SELECT source || ':' || entity_type || ':' || external_key, updated_at
            FROM ingestion.source_entity_map
            WHERE (entity_type = 'issuer' AND internal_id = ANY(%s::uuid[]))
               OR (entity_type = 'instrument' AND internal_id IN (
                   SELECT instrument_id FROM reference.instrument WHERE issuer_id = ANY(%s::uuid[])
               ))
               OR (entity_type = 'listing' AND internal_id IN (
                   SELECT l.listing_id FROM reference.listing l
                   JOIN reference.instrument i ON i.instrument_id = l.instrument_id
                   WHERE i.issuer_id = ANY(%s::uuid[])
               ))
            """,
            (issuer_ids, issuer_ids, issuer_ids),
        )
        snap["source_entity_map"] = {row[0]: row[1] for row in await cur.fetchall()}
        return snap


@pytest_asyncio.fixture
async def ingestion_env(
    tmp_path: Path,
) -> AsyncIterator[
    tuple[PostgresClient, ReferenceIngestionOrchestrator, SyntheticNamespace, list[Any]]
]:
    postgres = PostgresClient(Settings())
    await postgres.connect(wait=True)
    settings = IngestionSettings(
        ingestion_raw_store_dir=tmp_path / "raw_store",
        ingestion_max_concurrency=2,
    )
    orch = ReferenceIngestionOrchestrator(
        postgres,
        settings,
        raw_store=LocalRawArtifactStore(tmp_path / "raw_store"),
    )
    # Verify idempotent DDL application works cleanly on both fresh and existing DBs.
    await orch.ensure_schema()
    await orch.ensure_schema()

    ns = SyntheticNamespace()
    run_ids: list[Any] = []
    try:
        yield postgres, orch, ns, run_ids
    finally:
        await cleanup_test_ciks(postgres, ns.ciks, run_ids, ns.tickers)
        await orch.close()
        await postgres.close()
