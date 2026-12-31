"""Domain-agnostic RFC 9457 Problem Details exception handlers and pluggable mapper registry."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from sw.api.schemas.common import ProblemDetail
from sw.core.database.errors import DB_UNAVAILABLE_EXCEPTIONS, QUERY_TIMEOUT_EXCEPTIONS

logger = logging.getLogger(__name__)

PROBLEM_MEDIA_TYPE = "application/problem+json"
ERROR_URN_PREFIX = "urn:dilligence:error:"
REQUEST_URN_PREFIX = "urn:dilligence:request:"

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


@dataclass(frozen=True, slots=True)
class ProblemSpec:
    """Declarative RFC 9457 Problem Details specification returned by domain exception mappers."""

    status_code: int
    title: str
    code: str
    detail: str
    constraint: str | None = None
    item_index: int | None = None
    matches: list[Any] | None = None
    errors: list[Any] | None = None
    headers: dict[str, str] | None = None


DomainErrorMapper = Callable[[Any], ProblemSpec | None]


@dataclass(frozen=True, slots=True)
class DomainErrorRegistration:
    """Pluggable registration binding a domain base exception to its RFC 9457 mapper."""

    base_exception: type[Exception]
    mapper: DomainErrorMapper
    fallback_code: str


def _request_instance(request: Request) -> str:
    request_id = getattr(request.state, "request_id", None)
    if isinstance(request_id, str) and request_id:
        return f"{REQUEST_URN_PREFIX}{request_id}"
    return request.url.path


def build_problem_response(
    *,
    request: Request,
    spec: ProblemSpec,
) -> JSONResponse:
    """Serialize a ProblemSpec into an RFC 9457 application/problem+json response."""
    payload = ProblemDetail(
        type=f"{ERROR_URN_PREFIX}{spec.code}",
        title=spec.title,
        status=spec.status_code,
        detail=spec.detail,
        code=spec.code,
        instance=_request_instance(request),
        constraint=spec.constraint,
        item_index=spec.item_index,
        matches=spec.matches,
        errors=spec.errors,
    )
    return JSONResponse(
        status_code=spec.status_code,
        content=payload.model_dump(exclude_none=True),
        media_type=PROBLEM_MEDIA_TYPE,
        headers=spec.headers,
    )


def register_domain_error_mapper(
    app: FastAPI,
    registration: DomainErrorRegistration,
) -> None:
    """Attach a pluggable domain exception mapper onto a FastAPI application."""

    async def _domain_exception_handler(
        request: Request,
        exc: Exception,
    ) -> JSONResponse:
        spec = registration.mapper(exc)
        if spec is not None:
            return build_problem_response(request=request, spec=spec)

        logger.exception(
            "Unhandled %s on %s %s",
            type(exc).__name__,
            request.method,
            request.url.path,
        )
        return build_problem_response(
            request=request,
            spec=ProblemSpec(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                title="Internal Server Error",
                code=registration.fallback_code,
                detail="An unexpected internal error occurred.",
            ),
        )

    app.add_exception_handler(registration.base_exception, _domain_exception_handler)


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
    return build_problem_response(
        request=request,
        spec=ProblemSpec(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            title="Unprocessable Entity",
            code="validation_error",
            detail=detail,
            errors=encoded_errors,
        ),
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
    return build_problem_response(
        request=request,
        spec=ProblemSpec(
            status_code=exc.status_code,
            title=title,
            code=code,
            detail=detail,
            headers=dict(exc.headers) if exc.headers else None,
        ),
    )


async def db_unavailable_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    """Translate database connectivity and pool exhaustion failures into RFC 9457 503."""
    _ = exc
    logger.exception("Database unavailable on %s %s", request.method, request.url.path)
    return build_problem_response(
        request=request,
        spec=ProblemSpec(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            title="Service Unavailable",
            code="service_unavailable",
            detail="Database service is temporarily unavailable.",
        ),
    )


async def query_timeout_exception_handler(
    request: Request,
    exc: Exception,
) -> JSONResponse:
    """Translate database statement_timeout cancellations into RFC 9457 504."""
    logger.warning("Database query timed out on %s %s: %s", request.method, request.url.path, exc)
    return build_problem_response(
        request=request,
        spec=ProblemSpec(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            title="Gateway Timeout",
            code="query_timeout",
            detail="Database query exceeded the allowed statement timeout.",
        ),
    )


def register_exception_handlers(
    app: FastAPI,
    *,
    domain_mappers: Sequence[DomainErrorRegistration] = (),
) -> None:
    """Attach core RFC 9457 exception handlers and any registered domain error mappers."""
    for registration in domain_mappers:
        register_domain_error_mapper(app, registration)
    app.add_exception_handler(RequestValidationError, request_validation_exception_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    for exc_cls in DB_UNAVAILABLE_EXCEPTIONS:
        app.add_exception_handler(exc_cls, db_unavailable_exception_handler)
    for exc_cls in QUERY_TIMEOUT_EXCEPTIONS:
        app.add_exception_handler(exc_cls, query_timeout_exception_handler)
