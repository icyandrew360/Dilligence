"""Domain-agnostic ingestion primitives (HTTP base, raw store, run & quarantine audit)."""

from sw.core.ingestion.config import CoreIngestionSettings
from sw.core.ingestion.enums import (
    IngestionMode,
    IngestionScope,
    QuarantineSeverity,
    QuarantineStage,
    RunStatus,
)
from sw.core.ingestion.http import (
    RETRYABLE_HTTP_STATUSES,
    AsyncTokenBucket,
    BaseHttpConnector,
    FetchedPayload,
    RetryableHttpError,
    parse_retry_after,
    retry_with_backoff,
)
from sw.core.ingestion.models import IngestionModel, QuarantineEvent
from sw.core.ingestion.persistence import (
    INGESTION_DDL_PATH,
    IngestionRunRecord,
    IngestionRunRepository,
    QuarantineRecord,
    RawArtifactRecord,
    RawArtifactRepository,
    ensure_ingestion_schema,
)
from sw.core.ingestion.raw_store import (
    LocalRawArtifactStore,
    RawArtifactStore,
    StoredArtifact,
    archive_raw_payload,
)

__all__ = [
    "INGESTION_DDL_PATH",
    "RETRYABLE_HTTP_STATUSES",
    "AsyncTokenBucket",
    "BaseHttpConnector",
    "CoreIngestionSettings",
    "FetchedPayload",
    "IngestionMode",
    "IngestionModel",
    "IngestionRunRecord",
    "IngestionRunRepository",
    "IngestionScope",
    "LocalRawArtifactStore",
    "QuarantineEvent",
    "QuarantineRecord",
    "QuarantineSeverity",
    "QuarantineStage",
    "RawArtifactRecord",
    "RawArtifactRepository",
    "RawArtifactStore",
    "RetryableHttpError",
    "RunStatus",
    "StoredArtifact",
    "archive_raw_payload",
    "ensure_ingestion_schema",
    "parse_retry_after",
    "retry_with_backoff",
]
