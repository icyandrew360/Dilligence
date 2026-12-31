"""Domain-agnostic FastAPI dependencies shared across all API verticals."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import Depends, Query

from sw.core.database import DatabaseManager, PostgresClient, get_db, get_postgres

DatabaseDep = Annotated[DatabaseManager, Depends(get_db)]
PostgresDep = Annotated[PostgresClient, Depends(get_postgres)]


def resolve_as_of_date(
    as_of: Annotated[
        date | None,
        Query(
            description=(
                "Point-in-time date (YYYY-MM-DD). Defaults to today's UTC date when omitted."
            ),
        ),
    ] = None,
) -> date:
    """Return the requested point-in-time date or today's UTC date."""
    return as_of if as_of is not None else datetime.now(UTC).date()


AsOfDateDep = Annotated[date, Depends(resolve_as_of_date)]

__all__ = [
    "AsOfDateDep",
    "DatabaseDep",
    "PostgresDep",
    "resolve_as_of_date",
]
