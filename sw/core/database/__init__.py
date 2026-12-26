"""Database clients, connection lifecycle management, and shared row factories."""

from typing import Any

from sw.core.database.clickhouse import ClickHouseClient
from sw.core.database.errors import (
    DB_UNAVAILABLE_EXCEPTIONS,
    QUERY_TIMEOUT_EXCEPTIONS,
    DatabaseError,
    DatabaseUnavailableError,
    QueryTimeoutError,
)
from sw.core.database.manager import (
    DatabaseManager,
    get_clickhouse,
    get_db,
    get_postgres,
)
from sw.core.database.postgres import PostgresClient
from sw.core.database.rows import pydantic_row

__all__ = [
    "DB_UNAVAILABLE_EXCEPTIONS",
    "QUERY_TIMEOUT_EXCEPTIONS",
    "ClickHouseClient",
    "DatabaseError",
    "DatabaseManager",
    "DatabaseUnavailableError",
    "PostgresClient",
    "QueryTimeoutError",
    "db",
    "get_clickhouse",
    "get_db",
    "get_postgres",
    "pydantic_row",
]


def __getattr__(name: str) -> Any:
    if name == "db":
        return get_db()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
