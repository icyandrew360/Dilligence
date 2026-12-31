"""Security Master domain-to-HTTP RFC 9457 exception mapper."""

from __future__ import annotations

from fastapi import status
from fastapi.encoders import jsonable_encoder

from sw.api.errors import DomainErrorRegistration, ProblemSpec
from sw.security_master.domain.exceptions import (
    AmbiguousResolutionError,
    DomainConstraintError,
    DuplicateEntityError,
    EntityNotFoundError,
    ForeignKeyViolationError,
    InvalidQueryError,
    SecurityMasterError,
    TemporalOverlapError,
    TemporalValidationError,
)

_SECURITY_MASTER_ERROR_TABLE: tuple[tuple[type[SecurityMasterError], int, str, str], ...] = (
    (EntityNotFoundError, status.HTTP_404_NOT_FOUND, "Not Found", "entity_not_found"),
    (TemporalOverlapError, status.HTTP_409_CONFLICT, "Conflict", "temporal_overlap"),
    (DuplicateEntityError, status.HTTP_409_CONFLICT, "Conflict", "duplicate_entity"),
    (AmbiguousResolutionError, status.HTTP_409_CONFLICT, "Conflict", "ambiguous_resolution"),
    (
        TemporalValidationError,
        status.HTTP_409_CONFLICT,
        "Conflict",
        "temporal_validation_error",
    ),
    (
        ForeignKeyViolationError,
        status.HTTP_409_CONFLICT,
        "Conflict",
        "foreign_key_violation",
    ),
    (
        DomainConstraintError,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "Unprocessable Entity",
        "domain_constraint_violation",
    ),
    (
        InvalidQueryError,
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        "Unprocessable Entity",
        "validation_error",
    ),
)


def map_security_master_error(exc: SecurityMasterError) -> ProblemSpec | None:
    """Translate SecurityMasterError subclasses into deterministic RFC 9457 specs."""
    for exc_type, status_code, title, code in _SECURITY_MASTER_ERROR_TABLE:
        if isinstance(exc, exc_type):
            matches = (
                jsonable_encoder(list(exc.matches))
                if isinstance(exc, AmbiguousResolutionError)
                else None
            )
            item_index = exc.item_index if isinstance(exc, AmbiguousResolutionError) else None
            return ProblemSpec(
                status_code=status_code,
                title=title,
                code=code,
                detail=str(exc),
                constraint=exc.constraint_name,
                item_index=item_index,
                matches=matches,
            )
    return None


SECURITY_MASTER_ERROR_REGISTRATION = DomainErrorRegistration(
    base_exception=SecurityMasterError,
    mapper=map_security_master_error,
    fallback_code="security_master_error",
)

__all__ = [
    "SECURITY_MASTER_ERROR_REGISTRATION",
    "map_security_master_error",
]
