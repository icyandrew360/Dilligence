"""Content-addressed raw artifact storage protocol, local FS store, manifest repo, and archiver."""

from sw.core.ingestion.raw_store.archiver import archive_raw_payload
from sw.core.ingestion.raw_store.artifact_repo import RawArtifactRecord, RawArtifactRepository
from sw.core.ingestion.raw_store.base import RawArtifactStore, StoredArtifact
from sw.core.ingestion.raw_store.local import LocalRawArtifactStore

__all__ = [
    "LocalRawArtifactStore",
    "RawArtifactRecord",
    "RawArtifactRepository",
    "RawArtifactStore",
    "StoredArtifact",
    "archive_raw_payload",
]
