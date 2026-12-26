"""External reference-data connectors (SEC EDGAR HTTP/ZIP and OpenFIGI)."""

from sw.ingestion.connectors.http import (
    RETRYABLE_HTTP_STATUSES,
    AsyncTokenBucket,
    BaseHttpConnector,
    FetchedPayload,
    RetryableHttpError,
    parse_retry_after,
    retry_with_backoff,
)
from sw.ingestion.connectors.openfigi import OpenFigiConnector
from sw.ingestion.connectors.sec_edgar import SecEdgarConnector
from sw.ingestion.connectors.sec_zip import (
    SecZipIssuerBundle,
    SecZipMemberGroup,
    group_submissions_zip_members,
    iter_submissions_zip_grouped,
)

__all__ = [
    "RETRYABLE_HTTP_STATUSES",
    "AsyncTokenBucket",
    "BaseHttpConnector",
    "FetchedPayload",
    "OpenFigiConnector",
    "RetryableHttpError",
    "SecEdgarConnector",
    "SecZipIssuerBundle",
    "SecZipMemberGroup",
    "group_submissions_zip_members",
    "iter_submissions_zip_grouped",
    "parse_retry_after",
    "retry_with_backoff",
]
