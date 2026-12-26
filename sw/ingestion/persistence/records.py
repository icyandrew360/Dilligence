"""PostgreSQL ingestion.* operational metadata record models."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from sw.ingestion.enums import (
    IngestionMode,
    IngestionScope,
    QuarantineSeverity,
    QuarantineStage,
    RunStatus,
)
from sw.ingestion.models import IngestionModel


class IngestionRunRecord(IngestionModel):
    run_id: UUID
    pipeline_name: str
    mode: IngestionMode
    scope: IngestionScope
    status: RunStatus
    as_of_date: date
    config_json: dict[str, Any] = Field(default_factory=dict)
    metrics_json: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime
    completed_at: datetime | None = None
    error_summary: str | None = None


class RawArtifactRecord(IngestionModel):
    artifact_id: UUID
    run_id: UUID
    source: str
    artifact_type: str
    entity_key: str
    content_sha256: str
    storage_uri: str
    http_etag: str | None = None
    http_last_modified: str | None = None
    byte_size: int
    fetched_at: datetime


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


class QuarantineRecord(IngestionModel):
    quarantine_id: UUID
    run_id: UUID
    source: str
    entity_key: str
    stage: QuarantineStage
    severity: QuarantineSeverity
    failure_code: str
    detail: str
    payload_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    resolved_at: datetime | None = None
