"""Shared governance/audit record DTOs, quarantine events, and base run metrics."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from sw.core.audit.enums import (
    IngestionMode,
    IngestionScope,
    QuarantineSeverity,
    QuarantineStage,
    RunStatus,
)


class AuditModel(BaseModel):
    """Immutable Pydantic v2 base model for operational audit and staging records."""

    model_config = ConfigDict(from_attributes=True, frozen=True)


class QuarantineEvent(AuditModel):
    """In-memory quarantine event buffered during processing and flushed independently."""

    source: str
    entity_key: str
    stage: QuarantineStage
    severity: QuarantineSeverity
    failure_code: str
    detail: str
    payload_json: dict[str, Any] = Field(default_factory=dict)


class IngestionRunRecord(AuditModel):
    """Persisted row from ingestion.ingestion_run."""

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


class QuarantineRecord(AuditModel):
    """Persisted row from ingestion.quarantine_record."""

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


@dataclass
class BaseRunMetrics:
    """Shared mutable run-metrics base providing quarantine severity counters and serialization."""

    quarantine_errors: int = 0
    quarantine_warnings: int = 0
    quarantine_infos: int = 0

    def record_quarantine(self, severity: QuarantineSeverity | str) -> None:
        sev = str(severity)
        if sev == "error":
            self.quarantine_errors += 1
        elif sev == "warning":
            self.quarantine_warnings += 1
        else:
            self.quarantine_infos += 1

    def to_dict(self) -> dict[str, int]:
        return asdict(self)
