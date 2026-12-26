"""Platform-level database exception types and driver exception classifications."""

from __future__ import annotations

import psycopg
import psycopg_pool
from psycopg import errors as pg_errors


class DatabaseError(Exception):
    """Base exception for infrastructure-level database failures."""


class DatabaseUnavailableError(DatabaseError):
    """Raised when the database cannot be reached or the connection pool is exhausted."""


class QueryTimeoutError(DatabaseError):
    """Raised when a database query is canceled due to statement_timeout."""


DB_UNAVAILABLE_EXCEPTIONS: tuple[type[Exception], ...] = (
    DatabaseUnavailableError,
    psycopg.OperationalError,
    psycopg_pool.PoolTimeout,
)

QUERY_TIMEOUT_EXCEPTIONS: tuple[type[Exception], ...] = (
    QueryTimeoutError,
    pg_errors.QueryCanceled,
)

__all__ = [
    "DB_UNAVAILABLE_EXCEPTIONS",
    "QUERY_TIMEOUT_EXCEPTIONS",
    "DatabaseError",
    "DatabaseUnavailableError",
    "QueryTimeoutError",
]
