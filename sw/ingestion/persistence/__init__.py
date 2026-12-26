"""Ingestion persistence layer: metadata repositories, DB records, and SCD2 reconciler."""

from sw.ingestion.persistence.artifact_repo import RawArtifactRepository
from sw.ingestion.persistence.crosswalk_repo import CrosswalkRepository
from sw.ingestion.persistence.reconciler import IdempotentReconciler, IssuerReconcileOutcome
from sw.ingestion.persistence.records import (
    IngestionRunRecord,
    IssuerSyncStateRecord,
    OpenFigiCacheEntry,
    QuarantineRecord,
    RawArtifactRecord,
    SourceEntityMapRecord,
)
from sw.ingestion.persistence.run_repo import IngestionRunRepository
from sw.ingestion.persistence.schema import INGESTION_DDL_PATH, ensure_ingestion_schema

__all__ = [
    "INGESTION_DDL_PATH",
    "CrosswalkRepository",
    "IdempotentReconciler",
    "IngestionRunRecord",
    "IngestionRunRepository",
    "IssuerReconcileOutcome",
    "IssuerSyncStateRecord",
    "OpenFigiCacheEntry",
    "QuarantineRecord",
    "RawArtifactRecord",
    "RawArtifactRepository",
    "SourceEntityMapRecord",
    "ensure_ingestion_schema",
]
