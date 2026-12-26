"""Domain exception hierarchy and PostgreSQL error translator."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from typing import Any

from psycopg import errors as pg_errors


class SecurityMasterError(Exception):
    """Base exception for Security Master domain and persistence errors."""

    def __init__(
        self,
        message: str,
        *,
        constraint_name: str | None = None,
        error_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.constraint_name = constraint_name
        self.error_code = error_code


class EntityNotFoundError(SecurityMasterError):
    """Raised when a referenced Security Master entity does not exist."""


class ForeignKeyViolationError(SecurityMasterError):
    """Raised when a foreign-key parent is missing or a restricted delete/update fails."""


class DuplicateEntityError(SecurityMasterError):
    """Raised when a unique constraint is violated (e.g., accession_number, is_primary)."""


class TemporalOverlapError(SecurityMasterError):
    """Raised when a temporal interval violates a PostgreSQL EXCLUDE USING gist constraint."""


class TemporalValidationError(SecurityMasterError):
    """Raised when a temporal transition violates domain rules before/during persistence."""


class DomainConstraintError(SecurityMasterError):
    """Raised when a PostgreSQL CHECK constraint is violated."""


class InvalidQueryError(SecurityMasterError, ValueError):
    """Raised intentionally at query/parameter validation boundaries."""


class AmbiguousResolutionError(SecurityMasterError):
    """Raised when a point-in-time lookup matches multiple distinct entities."""

    def __init__(
        self,
        message: str,
        *,
        matches: Sequence[Any] = (),
        item_index: int | None = None,
        error_code: str | None = None,
    ) -> None:
        super().__init__(message, error_code=error_code)
        self.matches: tuple[Any, ...] = tuple(matches)
        self.item_index: int | None = item_index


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
