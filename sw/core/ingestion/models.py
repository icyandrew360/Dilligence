"""Domain-agnostic staging base model for external ingestion DTOs."""

from __future__ import annotations

from sw.core.audit.models import AuditModel


class IngestionModel(AuditModel):
    """Immutable Pydantic v2 base model for ingestion staging and cache records."""
