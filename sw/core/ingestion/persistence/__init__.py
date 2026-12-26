"""Core ingestion persistence repositories (runs, quarantine, raw artifacts) and DDL helper."""

from sw.core.ingestion.persistence.artifact_repo import RawArtifactRepository
from sw.core.ingestion.persistence.records import (
    IngestionRunRecord,
    QuarantineRecord,
    RawArtifactRecord,
)
from sw.core.ingestion.persistence.run_repo import IngestionRunRepository, SupportsMetricsDict
from sw.core.ingestion.persistence.schema import INGESTION_DDL_PATH, ensure_ingestion_schema

__all__ = [
    "INGESTION_DDL_PATH",
    "IngestionRunRecord",
    "IngestionRunRepository",
    "QuarantineRecord",
    "RawArtifactRecord",
    "RawArtifactRepository",
    "SupportsMetricsDict",
    "ensure_ingestion_schema",
]
