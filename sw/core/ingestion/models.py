"""Domain-agnostic staging base model and quarantine event DTO."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from sw.core.ingestion.enums import QuarantineSeverity, QuarantineStage


class IngestionModel(BaseModel):
    """Immutable Pydantic v2 base model for ingestion staging and metadata records."""

    model_config = ConfigDict(from_attributes=True, frozen=True)


class QuarantineEvent(IngestionModel):
    """In-memory quarantine event buffered during processing and flushed independently."""

    source: str
    entity_key: str
    stage: QuarantineStage
    severity: QuarantineSeverity
    failure_code: str
    detail: str
    payload_json: dict[str, Any] = Field(default_factory=dict)
