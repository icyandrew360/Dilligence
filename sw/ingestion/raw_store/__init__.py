"""Immutable raw artifact storage abstraction and local filesystem implementation."""

from sw.ingestion.raw_store.base import RawArtifactStore, StoredArtifact
from sw.ingestion.raw_store.local import LocalRawArtifactStore

__all__ = ["LocalRawArtifactStore", "RawArtifactStore", "StoredArtifact"]
