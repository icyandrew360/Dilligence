"""Shared raw payload archival helper combining RawArtifactStore and RawArtifactRepository."""

from __future__ import annotations

from uuid import UUID

from sw.core.database.postgres import PostgresClient
from sw.core.ingestion.persistence.artifact_repo import RawArtifactRepository
from sw.core.ingestion.raw_store.base import RawArtifactStore


async def archive_raw_payload(
    postgres: PostgresClient,
    raw_store: RawArtifactStore,
    *,
    run_id: UUID,
    source: str,
    artifact_type: str,
    entity_key: str,
    payload: bytes,
    http_etag: str | None = None,
    http_last_modified: str | None = None,
) -> tuple[UUID, str]:
    """Persist raw bytes to content-addressed storage and record their immutable manifest row."""
    stored = raw_store.put(source, artifact_type, payload)
    async with postgres.connection() as conn, conn.transaction():
        rec = await RawArtifactRepository(conn).record_raw_artifact(
            run_id=run_id,
            source=source,
            artifact_type=artifact_type,
            entity_key=entity_key,
            content_sha256=stored.content_sha256,
            storage_uri=stored.storage_uri,
            byte_size=stored.byte_size,
            http_etag=http_etag,
            http_last_modified=http_last_modified,
        )
    return rec.artifact_id, stored.content_sha256
