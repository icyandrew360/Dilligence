"""Centralized RFC 9457 Problem Details exception handlers for the FastAPI app."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse

from sw.api.schemas.common import ProblemDetail
from sw.security_master.domain.exceptions import (
    AmbiguousResolutionError,
    DomainConstraintError,
    DuplicateEntityError,
    EntityNotFoundError,
    ForeignKeyViolationError,
    SecurityMasterError,
    TemporalOverlapError,
    TemporalValidationError,
)

PROBLEM_MEDIA_TYPE = "application/problem+json"
_ERROR_URN_PREFIX = "urn:dilligence:error:"


def _problem_response(
    *,
    status_code: int,
    title: str,
    code: str,
    detail: str,
    constraint: str | None = None,
    matches: list[Any] | None = None,
) -> JSONResponse:
    payload = ProblemDetail(
        type=f"{_ERROR_URN_PREFIX}{code}",
        title=title,
        status=status_code,
        detail=detail,
        code=code,
        constraint=constraint,
        matches=matches,
    )
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(exclude_none=True),
        media_type=PROBLEM_MEDIA_TYPE,
    )


async def security_master_exception_handler(
    _request: Request,
    exc: SecurityMasterError,
) -> JSONResponse:
    """Translate SecurityMasterError subclasses into deterministic RFC 9457 responses."""
    if isinstance(exc, EntityNotFoundError):
        return _problem_response(
            status_code=status.HTTP_404_NOT_FOUND,
            title="Not Found",
            code="entity_not_found",
            detail=str(exc),
            constraint=exc.constraint_name,
        )
    if isinstance(exc, TemporalOverlapError):
        return _problem_response(
            status_code=status.HTTP_409_CONFLICT,
            title="Conflict",
            code="temporal_overlap",
            detail=str(exc),
            constraint=exc.constraint_name,
        )
    if isinstance(exc, DuplicateEntityError):
        return _problem_response(
            status_code=status.HTTP_409_CONFLICT,
            title="Conflict",
            code="duplicate_entity",
            detail=str(exc),
            constraint=exc.constraint_name,
        )
    if isinstance(exc, AmbiguousResolutionError):
        return _problem_response(
            status_code=status.HTTP_409_CONFLICT,
            title="Conflict",
            code="ambiguous_resolution",
            detail=str(exc),
            constraint=exc.constraint_name,
            matches=jsonable_encoder(list(exc.matches)),
        )
    if isinstance(exc, TemporalValidationError):
        return _problem_response(
            status_code=status.HTTP_409_CONFLICT,
            title="Conflict",
            code="temporal_validation_error",
            detail=str(exc),
            constraint=exc.constraint_name,
        )
    if isinstance(exc, ForeignKeyViolationError):
        return _problem_response(
            status_code=status.HTTP_409_CONFLICT,
            title="Conflict",
            code="foreign_key_violation",
            detail=str(exc),
            constraint=exc.constraint_name,
        )
    if isinstance(exc, DomainConstraintError):
        return _problem_response(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            title="Unprocessable Entity",
            code="domain_constraint_violation",
            detail=str(exc),
            constraint=exc.constraint_name,
        )
    return _problem_response(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        title="Internal Server Error",
        code="security_master_error",
        detail=str(exc),
        constraint=exc.constraint_name,
    )


async def value_error_exception_handler(
    _request: Request,
    exc: ValueError,
) -> JSONResponse:
    """Translate domain/query ValueError (including Pydantic ValidationError) into 422."""
    return _problem_response(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        title="Unprocessable Entity",
        code="validation_error",
        detail=str(exc),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all domain exception handlers to a FastAPI application instance."""
    app.add_exception_handler(SecurityMasterError, security_master_exception_handler)
    app.add_exception_handler(ValueError, value_error_exception_handler)
