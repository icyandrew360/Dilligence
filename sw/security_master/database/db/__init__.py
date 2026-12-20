"""Database clients and connection lifecycle management."""

from typing import Any

from sw.security_master.database.db.clickhouse import ClickHouseClient
from sw.security_master.database.db.manager import (
    DatabaseManager,
    get_clickhouse,
    get_db,
    get_postgres,
)
from sw.security_master.database.db.postgres import PostgresClient

__all__ = [
    "ClickHouseClient",
    "DatabaseManager",
    "PostgresClient",
    "db",
    "get_clickhouse",
    "get_db",
    "get_postgres",
]


def __getattr__(name: str) -> Any:
    if name == "db":
        return get_db()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
