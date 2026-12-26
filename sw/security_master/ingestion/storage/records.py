"""Security Master PostgreSQL ingestion.* metadata record models."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from sw.core.ingestion.models import IngestionModel


class OpenFigiCacheEntry(IngestionModel):
    id_type: str
    id_value: str
    exchange_filter: str
    response_json: dict[str, Any]
    response_sha256: str
    raw_artifact_id: UUID | None = None
    fetched_at: datetime


class IssuerSyncStateRecord(IngestionModel):
    source: str
    cik: str
    input_fingerprint_sha256: str
    parser_version: str
    filings_backfilled: bool
    last_run_id: UUID | None = None
    last_synced_at: datetime


class SourceEntityMapRecord(IngestionModel):
    source: str
    entity_type: str
    external_key: str
    internal_id: UUID
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    first_seen_run_id: UUID | None = None
    last_seen_run_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
