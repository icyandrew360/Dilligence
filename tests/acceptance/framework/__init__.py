"""Domain-agnostic acceptance testing framework for overarching platform features."""

from tests.acceptance.framework.api_client import AcceptanceApiClient, ApiTransportMode
from tests.acceptance.framework.cli import AcceptanceCliRunner, CliResult
from tests.acceptance.framework.db import (
    DEFAULT_CLICKHOUSE_INIT_DIR,
    DEFAULT_POSTGRES_INIT_DIR,
    EphemeralPostgresDatabase,
    PostgresTemplateManager,
    ephemeral_clickhouse_database,
    resolve_acceptance_settings,
)
from tests.acceptance.framework.harness import AcceptanceHarness
from tests.acceptance.framework.http_fake import (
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
