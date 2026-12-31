"""Unit tests for RFC 9457 error translation, middleware, and PIT query parameter parsers."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from typing import Annotated
from uuid import uuid4

import httpx
import psycopg
import psycopg_pool
import pytest
from fastapi import Depends, FastAPI, Query
from pydantic import BaseModel

import sw.api.dependencies.common as common_deps
from sw.api.dependencies.common import resolve_as_of_date
from sw.api.dependencies.security_master import get_universe_filter, parse_filing_as_of
from sw.api.errors import (
    PROBLEM_MEDIA_TYPE,
    DomainErrorRegistration,
    ProblemSpec,
    register_exception_handlers,
)
from sw.api.middleware import RequestContextMiddleware
from sw.api.routes.security_master import SECURITY_MASTER_ERROR_REGISTRATION
from sw.core.database.errors import DatabaseUnavailableError, QueryTimeoutError
from sw.security_master.application.dto import ResolvedSecurity, UniverseFilter
from sw.security_master.domain.enums import SecurityType, UniverseGrain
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
from sw.security_master.domain.models.base import UpperCodeStr


class _StrictModel(BaseModel):
    count: int


def _build_error_test_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(
        app,
        domain_mappers=(SECURITY_MASTER_ERROR_REGISTRATION,),
    )

    @app.get("/err/not-found")
    async def err_not_found() -> None:
        raise EntityNotFoundError("Issuer abc not found")

    @app.get("/err/overlap")
    async def err_overlap() -> None:
        raise TemporalOverlapError(
            "Temporal interval overlaps",
            constraint_name="excl_listing_ticker_exchange_ticker_valid",
        )

    @app.get("/err/duplicate")
    async def err_duplicate() -> None:
        raise DuplicateEntityError(
            "Unique constraint violated",
            constraint_name="uq_filing_accession_number",
        )

    @app.get("/err/ambiguous")
    async def err_ambiguous() -> None:
        match = ResolvedSecurity(
            issuer_id=uuid4(),
            instrument_id=uuid4(),
            listing_id=uuid4(),
            matched_scheme="TICKER",
            matched_value="TSYM",
            exchange="XNYS",
            currency="USD",
            ticker="TSYM",
            security_type=SecurityType.COMMON_STOCK,
        )
        raise AmbiguousResolutionError(
            "Ticker matched multiple exchanges",
            matches=[match],
            item_index=2,
        )

    @app.get("/err/temporal-validation")
    async def err_temporal_validation() -> None:
        raise TemporalValidationError("effective_date must be after active valid_from")

    @app.get("/err/fk")
    async def err_fk() -> None:
        raise ForeignKeyViolationError(
            "Foreign key violated",
            constraint_name="fk_instrument_issuer",
        )

    @app.get("/err/domain-constraint")
    async def err_domain_constraint() -> None:
        raise DomainConstraintError(
            "Check constraint violated",
            constraint_name="chk_listing_dates",
        )

    @app.get("/err/invalid-query")
    async def err_invalid_query() -> None:
        raise InvalidQueryError("start_date cannot be after end_date")

    @app.get("/err/base")
    async def err_base() -> None:
        raise SecurityMasterError("secret internal SQL state", constraint_name="internal_secret")

    @app.get("/err/raw-value-error")
    async def err_raw_value_error() -> None:
        raise ValueError("internal bug should not become 422")

    @app.get("/err/corrupt-db-row")
    async def err_corrupt_db_row() -> None:
        _StrictModel.model_validate({"count": "not-an-int"})

    @app.get("/err/pool-timeout")
    async def err_pool_timeout() -> None:
        raise psycopg_pool.PoolTimeout("pool exhausted for dsn=secret")

    @app.get("/err/operational")
    async def err_operational() -> None:
        raise psycopg.OperationalError("connection refused to secret host")

    @app.get("/err/query-timeout")
    async def err_query_timeout() -> None:
        raise psycopg.errors.QueryCanceled("canceling statement due to statement timeout")

    @app.get("/err/platform-db-unavailable")
    async def err_platform_db_unavailable() -> None:
        raise DatabaseUnavailableError("secret pool connection string")

    @app.get("/err/platform-query-timeout")
    async def err_platform_query_timeout() -> None:
        raise QueryTimeoutError("statement timeout exceeded")

    @app.get("/echo/ticker")
    async def echo_ticker(ticker: Annotated[UpperCodeStr, Query()]) -> dict[str, str]:
        return {"ticker": ticker}

    @app.get("/echo/universe-filter")
    async def echo_universe_filter(
        filt: Annotated[UniverseFilter, Depends(get_universe_filter)],
    ) -> dict[str, object]:
        return filt.model_dump(mode="json")

    return app


@pytest.mark.parametrize(
    ("path", "expected_status", "expected_code", "expected_constraint"),
    [
        ("/err/not-found", 404, "entity_not_found", None),
        ("/err/overlap", 409, "temporal_overlap", "excl_listing_ticker_exchange_ticker_valid"),
        ("/err/duplicate", 409, "duplicate_entity", "uq_filing_accession_number"),
        ("/err/temporal-validation", 409, "temporal_validation_error", None),
        ("/err/fk", 409, "foreign_key_violation", "fk_instrument_issuer"),
        ("/err/domain-constraint", 422, "domain_constraint_violation", "chk_listing_dates"),
        ("/err/invalid-query", 422, "validation_error", None),
        ("/err/pool-timeout", 503, "service_unavailable", None),
        ("/err/operational", 503, "service_unavailable", None),
        ("/err/platform-db-unavailable", 503, "service_unavailable", None),
        ("/err/query-timeout", 504, "query_timeout", None),
        ("/err/platform-query-timeout", 504, "query_timeout", None),
    ],
)
async def test_exception_mapping(
    path: str,
    expected_status: int,
    expected_code: str,
    expected_constraint: str | None,
) -> None:
    app = _build_error_test_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as async_client:
        resp = await async_client.get(path, headers={"X-Request-ID": "req-test-123"})

    assert resp.status_code == expected_status
    assert resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert resp.headers["x-request-id"] == "req-test-123"
    body = resp.json()
    assert body["type"] == f"urn:dilligence:error:{expected_code}"
    assert body["status"] == expected_status
    assert body["code"] == expected_code
    assert body["instance"] == "urn:dilligence:request:req-test-123"
    assert body["detail"]
    assert "secret" not in body["detail"]
    if expected_constraint is not None:
        assert body["constraint"] == expected_constraint
    else:
        assert "constraint" not in body


async def test_unrecognized_security_master_error_logs_and_hides_internal_detail(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = _build_error_test_app()
    with caplog.at_level(logging.ERROR, logger="sw.api.errors"):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as async_client:
            resp = await async_client.get("/err/base")

    assert resp.status_code == 500
    assert resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    body = resp.json()
    assert body["code"] == "security_master_error"
    assert "secret internal SQL state" not in body["detail"]
    assert "constraint" not in body
    assert any("Unhandled SecurityMasterError" in rec.message for rec in caplog.records)


@pytest.mark.parametrize("path", ["/err/raw-value-error", "/err/corrupt-db-row"])
async def test_internal_value_and_pydantic_errors_are_not_masked_as_422(path: str) -> None:
    app = _build_error_test_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as async_client:
        resp = await async_client.get(path)

    assert resp.status_code == 500


async def test_ambiguous_resolution_includes_matches_and_item_index() -> None:
    app = _build_error_test_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as async_client:
        resp = await async_client.get("/err/ambiguous")

    assert resp.status_code == 409
    assert resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    body = resp.json()
    assert body["code"] == "ambiguous_resolution"
    assert body["item_index"] == 2
    assert len(body["matches"]) == 1
    assert body["matches"][0]["ticker"] == "TSYM"
    assert body["matches"][0]["exchange"] == "XNYS"


async def test_request_validation_and_http_exceptions_use_problem_json() -> None:
    app = _build_error_test_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as async_client:
        # Missing required query parameter -> 422 ProblemDetail with errors list
        val_resp = await async_client.get("/echo/ticker")
        assert val_resp.status_code == 422
        assert val_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        val_body = val_resp.json()
        assert val_body["code"] == "validation_error"
        assert val_body["errors"]

        # Whitespace-only query param rejected cleanly at FastAPI boundary
        ws_resp = await async_client.get("/echo/ticker", params={"ticker": "   "})
        assert ws_resp.status_code == 422
        assert ws_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        assert ws_resp.json()["code"] == "validation_error"

        # Unknown route -> 404 ProblemDetail
        not_found = await async_client.get("/does-not-exist")
        assert not_found.status_code == 404
        assert not_found.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        assert not_found.json()["code"] == "not_found"

        # Method not allowed -> 405 ProblemDetail preserving Allow header
        method_err = await async_client.post("/echo/ticker")
        assert method_err.status_code == 405
        assert method_err.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        assert method_err.json()["code"] == "method_not_allowed"
        assert "allow" in method_err.headers


async def test_universe_filter_fastapi_query_parsing() -> None:
    app = _build_error_test_app()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as async_client:
        # Omitted query params preserve None defaults
        defaults = await async_client.get("/echo/universe-filter")
        assert defaults.status_code == 200
        assert defaults.json() == {
            "exchanges": None,
            "security_types": None,
            "currencies": None,
            "countries": None,
            "grain": UniverseGrain.LISTING,
            "require_active_ticker": False,
            "preferred_exchanges": None,
        }

        # Multi-value params normalize to uppercase tuples
        populated = await async_client.get(
            "/echo/universe-filter",
            params=[
                ("exchanges", "xnas"),
                ("exchanges", "xnys"),
                ("currencies", "usd"),
                ("countries", "us"),
                ("grain", "instrument"),
                ("require_active_ticker", "true"),
                ("preferred_exchanges", "xnys"),
            ],
        )
        assert populated.status_code == 200
        assert populated.json() == {
            "exchanges": ["XNAS", "XNYS"],
            "security_types": None,
            "currencies": ["USD"],
            "countries": ["US"],
            "grain": "instrument",
            "require_active_ticker": True,
            "preferred_exchanges": ["XNYS"],
        }

        # Empty or whitespace-only collection item -> 422 ProblemDetail (not 500)
        for bad_qs in ("?exchanges=", "?exchanges=%20", "?currencies="):
            bad_resp = await async_client.get(f"/echo/universe-filter{bad_qs}")
            assert bad_resp.status_code == 422
            assert bad_resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
            assert bad_resp.json()["code"] == "validation_error"


def test_resolve_as_of_date_uses_clock_deterministically(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _FixedDateTime(datetime):
        @classmethod
        def now(cls, tz: object = None) -> _FixedDateTime:
            return cls(2025, 6, 15, 23, 59, 59, tzinfo=UTC)

    monkeypatch.setattr(common_deps, "datetime", _FixedDateTime)
    assert resolve_as_of_date(date(2024, 6, 15)) == date(2024, 6, 15)
    assert resolve_as_of_date(None) == date(2025, 6, 15)


async def test_pluggable_domain_error_registration_supports_arbitrary_domains(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _CustomDomainError(Exception):
        pass

    class _KnownCustomError(_CustomDomainError):
        pass

    def _map_custom(exc: _CustomDomainError) -> ProblemSpec | None:
        if isinstance(exc, _KnownCustomError):
            return ProblemSpec(
                status_code=409,
                title="Conflict",
                code="custom_conflict",
                detail=str(exc),
            )
        return None

    app = FastAPI()
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(
        app,
        domain_mappers=(
            DomainErrorRegistration(
                base_exception=_CustomDomainError,
                mapper=_map_custom,
                fallback_code="custom_domain_error",
            ),
        ),
    )

    @app.get("/custom/known")
    async def custom_known() -> None:
        raise _KnownCustomError("custom conflict detected")

    @app.get("/custom/unknown")
    async def custom_unknown() -> None:
        raise _CustomDomainError("secret internal detail")

    with caplog.at_level(logging.ERROR, logger="sw.api.errors"):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as async_client:
            known = await async_client.get("/custom/known")
            unknown = await async_client.get("/custom/unknown")

    assert known.status_code == 409
    assert known.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert known.json()["code"] == "custom_conflict"
    assert known.json()["detail"] == "custom conflict detected"

    assert unknown.status_code == 500
    assert unknown.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    assert unknown.json()["code"] == "custom_domain_error"
    assert "secret" not in unknown.json()["detail"]
    assert any("Unhandled _CustomDomainError" in rec.message for rec in caplog.records)


def test_parse_filing_as_of_variants() -> None:
    assert parse_filing_as_of(None) is None
    assert parse_filing_as_of("2025-03-15") == datetime(
        2025, 3, 15, 23, 59, 59, 999999, tzinfo=UTC
    )
    parsed = parse_filing_as_of("2025-03-15T16:30:00Z")
    assert parsed == datetime(2025, 3, 15, 16, 30, 0, tzinfo=UTC)

    with pytest.raises(InvalidQueryError, match="timezone-aware"):
        parse_filing_as_of("2025-03-15T16:30:00")

    with pytest.raises(InvalidQueryError, match="empty"):
        parse_filing_as_of("   ")

    with pytest.raises(InvalidQueryError, match="Invalid as_of"):
        parse_filing_as_of("not-a-timestamp")

    with pytest.raises(InvalidQueryError, match="Invalid as_of"):
        parse_filing_as_of("2025-02-30")
