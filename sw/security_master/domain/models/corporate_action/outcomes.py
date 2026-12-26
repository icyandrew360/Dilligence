"""Corporate action apply options, execution outcomes, and ledger record models."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any
from uuid import UUID

from pydantic import Field

from sw.security_master.domain.enums import (
    AffectedEntityRole,
    AffectedEntityType,
    CorporateActionStatus,
    CorporateActionType,
)
from sw.security_master.domain.models.base import DomainModel


class CorporateActionAffectedEntity(DomainModel):
    """Audit link tying a corporate action event to an affected Security Master entity."""

    entity_type: AffectedEntityType
    entity_id: UUID
    role: AffectedEntityRole


class CorporateActionAffectedEntityRow(CorporateActionAffectedEntity):
    """Persisted row from ingestion.corporate_action_affected_entity."""

    event_id: UUID


class CorporateActionLedgerRecord(DomainModel):
    """Persisted corporate action event ledger record and its affected entities."""

    event_id: UUID
    source: str
    external_event_id: str
    event_fingerprint_sha256: str
    action_type: CorporateActionType
    effective_date: date
    announced_date: date | None = None
    sequence_no: int = 0
    status: CorporateActionStatus
    payload_json: dict[str, Any]
    result_json: dict[str, Any]
    error_code: str | None = None
    error_detail: str | None = None
    raw_artifact_id: UUID | None = None
    run_id: UUID | None = None
    applied_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    affected_entities: tuple[CorporateActionAffectedEntity, ...] = ()


class CorporateActionApplyOptions(DomainModel):
    """Execution flags controlling single-event or replay behavior."""

    dry_run: bool = False
    allow_historical_splice: bool = False


class CorporateActionOutcome(DomainModel):
    """Structured outcome returned by CorporateActionApplicationService and replay runs."""

    event_id: UUID | None = None
    source: str
    external_event_id: str
    event_fingerprint_sha256: str
    action_type: CorporateActionType
    effective_date: date
    status: CorporateActionStatus
    changed: bool
    dry_run: bool = False
    summary: dict[str, Any] = Field(default_factory=dict)
    affected_entities: tuple[CorporateActionAffectedEntity, ...] = ()
    lineage_edge_id: UUID | None = None
    error_code: str | None = None
    error_detail: str | None = None
