"""Domain-agnostic acceptance testing framework for overarching platform features."""

from sw.core.acceptance.api_client import AcceptanceApiClient, ApiTransportMode
from sw.core.acceptance.cli import AcceptanceCliRunner, CliResult
from sw.core.acceptance.db import (
    DEFAULT_CLICKHOUSE_INIT_DIR,
    DEFAULT_POSTGRES_INIT_DIR,
    EphemeralPostgresDatabase,
    PostgresTemplateManager,
    ephemeral_clickhouse_database,
    resolve_acceptance_settings,
)
from sw.core.acceptance.harness import AcceptanceHarness
from sw.core.acceptance.http_fake import (
    FakeHttpServer,
    FaultRule,
    RecordedRequest,
    conditional_bytes_response,
)

__all__ = [
    "DEFAULT_CLICKHOUSE_INIT_DIR",
    "DEFAULT_POSTGRES_INIT_DIR",
    "AcceptanceApiClient",
    "AcceptanceCliRunner",
    "AcceptanceHarness",
    "ApiTransportMode",
    "CliResult",
    "EphemeralPostgresDatabase",
    "FakeHttpServer",
    "FaultRule",
    "PostgresTemplateManager",
    "RecordedRequest",
    "conditional_bytes_response",
    "ephemeral_clickhouse_database",
    "resolve_acceptance_settings",
]
