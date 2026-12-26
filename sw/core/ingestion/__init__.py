"""Domain-agnostic external ingestion primitives (HTTP base connector & raw artifact store)."""

from sw.core.ingestion.config import CoreIngestionSettings
from sw.core.ingestion.http import (
    RETRYABLE_HTTP_STATUSES,
    AsyncTokenBucket,
    BaseHttpConnector,
    FetchedPayload,
    RetryableHttpError,
    parse_retry_after,
    retry_with_backoff,
)
from sw.core.ingestion.models import IngestionModel
from sw.core.ingestion.raw_store import (
    LocalRawArtifactStore,
    RawArtifactRecord,
    RawArtifactRepository,
    RawArtifactStore,
    StoredArtifact,
    archive_raw_payload,
)

__all__ = [
    "RETRYABLE_HTTP_STATUSES",
    "AsyncTokenBucket",
    "BaseHttpConnector",
    "CoreIngestionSettings",
    "FetchedPayload",
    "IngestionModel",
    "LocalRawArtifactStore",
    "RawArtifactRecord",
    "RawArtifactRepository",
    "RawArtifactStore",
    "RetryableHttpError",
    "StoredArtifact",
    "archive_raw_payload",
    "parse_retry_after",
    "retry_with_backoff",
]
