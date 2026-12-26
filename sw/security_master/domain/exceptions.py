"""Pure Security Master domain exception hierarchy (driver-agnostic)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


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
    """Raised when a temporal interval violates a non-overlapping temporal exclusion invariant."""


class TemporalValidationError(SecurityMasterError):
    """Raised when a temporal transition violates domain rules before/during persistence."""


class DomainConstraintError(SecurityMasterError):
    """Raised when a domain check constraint or business invariant is violated."""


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
