"""Protocol and value types for immutable content-addressed raw payload storage."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class StoredArtifact:
    """Descriptor returned when persisting an unmodified payload to RawArtifactStore."""

    storage_uri: str
    content_sha256: str
    byte_size: int


class RawArtifactStore(Protocol):
    """Content-addressed append-only storage protocol (local FS in v1, S3-ready)."""

    def put(self, source: str, artifact_type: str, payload: bytes) -> StoredArtifact:
        """Persist raw bytes idempotently and return its content-addressed URI & SHA-256."""
        ...

    def get(self, storage_uri: str) -> bytes:
        """Read back the exact raw bytes stored at storage_uri."""
        ...

    def exists(self, storage_uri: str) -> bool:
        """Return True if the artifact exists in the backing store."""
        ...
