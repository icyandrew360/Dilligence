"""Centralized RFC 9457 Problem Details exception handlers for the FastAPI app."""

from __future__ import annotations

import logging
from http import HTTPStatus
from typing import Any

import psycopg
import psycopg_pool
from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import errors as pg_errors
from starlette.exceptions import HTTPException as StarletteHTTPException

from sw.api.schemas.common import ProblemDetail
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

logger = logging.getLogger(__name__)

PROBLEM_MEDIA_TYPE = "application/problem+json"
_ERROR_URN_PREFIX = "urn:dilligence:error:"
_REQUEST_URN_PREFIX = "urn:dilligence:request:"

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

_HTTP_STATUS_CODES: dict[int, str] = {
    status.HTTP_400_BAD_REQUEST: "bad_request",
    status.HTTP_401_UNAUTHORIZED: "unauthorized",
    status.HTTP_403_FORBIDDEN: "forbidden",
    status.HTTP_404_NOT_FOUND: "not_found",
    status.HTTP_405_METHOD_NOT_ALLOWED: "method_not_allowed",
    status.HTTP_409_CONFLICT: "conflict",
    status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: "unsupported_media_type",
    status.HTTP_422_UNPROCESSABLE_CONTENT: "validation_error",
    status.HTTP_429_TOO_MANY_REQUESTS: "too_many_requests",
    status.HTTP_503_SERVICE_UNAVAILABLE: "service_unavailable",
    status.HTTP_504_GATEWAY_TIMEOUT: "gateway_timeout",
}


def _request_instance(request: Request) -> str:
    request_id = getattr(request.state, "request_id", None)
    if isinstance(request_id, str) and request_id:
        return f"{_REQUEST_URN_PREFIX}{request_id}"
    return request.url.path


def _problem_response(
    *,
    request: Request,
    status_code: int,
    title: str,
    code: str,
    detail: str,
    constraint: str | None = None,
    item_index: int | None = None,
    matches: list[Any] | None = None,
    errors: list[Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    payload = ProblemDetail(
        type=f"{_ERROR_URN_PREFIX}{code}",
        title=title,
        status=status_code,
        detail=detail,
        code=code,
        instance=_request_instance(request),
        constraint=constraint,
        item_index=item_index,
        matches=matches,
        errors=errors,
    )
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(exclude_none=True),
        media_type=PROBLEM_MEDIA_TYPE,
        headers=headers,
    )


async def security_master_exception_handler(
    request: Request,
    exc: SecurityMasterError,
) -> JSONResponse:
    """Translate SecurityMasterError subclasses into deterministic RFC 9457 responses."""
    for exc_type, status_code, title, code in _SECURITY_MASTER_ERROR_TABLE:
        if isinstance(exc, exc_type):
            matches = (
                jsonable_encoder(list(exc.matches))
                if isinstance(exc, AmbiguousResolutionError)
                else None
            )
            item_index = exc.item_index if isinstance(exc, AmbiguousResolutionError) else None
            return _problem_response(
                request=request,
                status_code=status_code,
                title=title,
                code=code,
                detail=str(exc),
                constraint=exc.constraint_name,
                item_index=item_index,
                matches=matches,
            )

    logger.exception("Unhandled SecurityMasterError on %s %s", request.method, request.url.path)
    return _problem_response(
        request=request,
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        title="Internal Server Error",
        code="security_master_error",
        detail="An unexpected internal error occurred.",
    )


async def request_validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    """Translate FastAPI RequestValidationError into RFC 9457 application/problem+json."""
    encoded_errors = jsonable_encoder(exc.errors())
    first_msg = (
        encoded_errors[0].get("msg")
        if encoded_errors and isinstance(encoded_errors[0], dict)
        else None
    )
    detail = (
        f"Request validation failed: {first_msg}"
        if isinstance(first_msg, str) and first_msg
        else "Request validation failed."
    )
    return _problem_response(
        request=request,
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        title="Unprocessable Entity",
        code="validation_error",
        detail=detail,
        errors=encoded_errors,
    )


async def http_exception_handler(
    request: Request,
    exc: StarletteHTTPException,
) -> JSONResponse:
    """Translate Starlette/FastAPI HTTPException (404, 405, etc.) into RFC 9457 format."""
    try:
        title = HTTPStatus(exc.status_code).phrase
    except ValueError:
        title = "HTTP Error"
    code = _HTTP_STATUS_CODES.get(exc.status_code, f"http_{exc.status_code}")
    detail = str(exc.detail) if exc.detail is not None else title
    return _problem_response(
        request=request,
        status_code=exc.status_code,
        title=title,
        code=code,
        detail=detail,
        headers=dict(exc.headers) if exc.headers else None,
    )


async def db_unavailable_exception_handler(
    request: Request,
    exc: psycopg.OperationalError | psycopg_pool.PoolTimeout,
) -> JSONResponse:
    """Translate database connectivity and pool exhaustion failures into RFC 9457 503."""
    logger.exception("Database unavailable on %s %s", request.method, request.url.path)
    return _problem_response(
        request=request,
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        title="Service Unavailable",
        code="service_unavailable",
        detail="Database service is temporarily unavailable.",
    )


async def query_timeout_exception_handler(
    request: Request,
    exc: pg_errors.QueryCanceled,
) -> JSONResponse:
    """Translate PostgreSQL statement_timeout cancellations into RFC 9457 504."""
    logger.warning("Database query timed out on %s %s: %s", request.method, request.url.path, exc)
    return _problem_response(
        request=request,
        status_code=status.HTTP_504_GATEWAY_TIMEOUT,
        title="Gateway Timeout",
        code="query_timeout",
        detail="Database query exceeded the allowed statement timeout.",
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all RFC 9457 exception handlers to a FastAPI application instance."""
    app.add_exception_handler(SecurityMasterError, security_master_exception_handler)
    app.add_exception_handler(RequestValidationError, request_validation_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(psycopg_pool.PoolTimeout, db_unavailable_exception_handler)
    app.add_exception_handler(psycopg.OperationalError, db_unavailable_exception_handler)
    app.add_exception_handler(pg_errors.QueryCanceled, query_timeout_exception_handler)
