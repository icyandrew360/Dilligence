"""Immutable content-addressed raw payload storage abstractions and archival helper."""

from sw.core.ingestion.raw_store.archiver import archive_raw_payload
from sw.core.ingestion.raw_store.base import RawArtifactStore, StoredArtifact
from sw.core.ingestion.raw_store.local import LocalRawArtifactStore

__all__ = [
    "LocalRawArtifactStore",
    "RawArtifactStore",
    "StoredArtifact",
    "archive_raw_payload",
]
