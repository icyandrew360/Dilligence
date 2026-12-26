"""PostgreSQL error translation into semantic Security Master domain exceptions."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from psycopg import errors as pg_errors

from sw.security_master.domain.exceptions import (
    DomainConstraintError,
    DuplicateEntityError,
    ForeignKeyViolationError,
    TemporalOverlapError,
)


@asynccontextmanager
async def translate_pg_errors() -> AsyncIterator[None]:
    """Translate psycopg database errors into semantic Security Master domain exceptions."""
    try:
        yield
    except pg_errors.ExclusionViolation as exc:
        constraint = exc.diag.constraint_name
        raise TemporalOverlapError(
            f"Temporal interval overlaps an existing record (constraint={constraint})",
            constraint_name=constraint,
        ) from exc
    except pg_errors.UniqueViolation as exc:
        constraint = exc.diag.constraint_name
        raise DuplicateEntityError(
            f"Unique constraint violated (constraint={constraint})",
            constraint_name=constraint,
        ) from exc
    except pg_errors.ForeignKeyViolation as exc:
        constraint = exc.diag.constraint_name
        raise ForeignKeyViolationError(
            f"Foreign key constraint violated (constraint={constraint})",
            constraint_name=constraint,
        ) from exc
    except pg_errors.CheckViolation as exc:
        constraint = exc.diag.constraint_name
        raise DomainConstraintError(
            f"Domain check constraint violated (constraint={constraint})",
            constraint_name=constraint,
        ) from exc
