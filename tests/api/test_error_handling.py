"""Unit tests for RFC 9457 error translation and PIT query parameter parsers."""

from __future__ import annotations

from datetime import UTC, date, datetime
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI

from sw.api.dependencies import get_universe_filter, parse_filing_as_of, resolve_as_of_date
from sw.api.errors import PROBLEM_MEDIA_TYPE, register_exception_handlers
from sw.security_master.domain.enums import SecurityType, UniverseGrain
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
from sw.security_master.services.models import ResolvedSecurity


def _build_error_test_app() -> FastAPI:
    app = FastAPI()
    register_exception_handlers(app)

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
            matched_value="SHOP",
            exchange="XNYS",
            currency="USD",
            ticker="SHOP",
            security_type=SecurityType.COMMON_STOCK,
        )
        raise AmbiguousResolutionError("Ticker matched multiple exchanges", matches=[match])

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

    @app.get("/err/value")
    async def err_value() -> None:
        raise ValueError("start_date cannot be after end_date")

    @app.get("/err/base")
    async def err_base() -> None:
        raise SecurityMasterError("Unexpected domain error")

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
        ("/err/value", 422, "validation_error", None),
        ("/err/base", 500, "security_master_error", None),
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
        resp = await async_client.get(path)

    assert resp.status_code == expected_status
    assert resp.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
    body = resp.json()
    assert body["type"] == f"urn:dilligence:error:{expected_code}"
    assert body["status"] == expected_status
    assert body["code"] == expected_code
    assert body["detail"]
    if expected_constraint is not None:
        assert body["constraint"] == expected_constraint
    else:
        assert "constraint" not in body


async def test_ambiguous_resolution_includes_matches() -> None:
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
    assert len(body["matches"]) == 1
    assert body["matches"][0]["ticker"] == "SHOP"
    assert body["matches"][0]["exchange"] == "XNYS"


def test_resolve_as_of_date_defaults_to_utc_today() -> None:
    assert resolve_as_of_date(date(2024, 6, 15)) == date(2024, 6, 15)
    assert resolve_as_of_date(None) == datetime.now(UTC).date()


def test_parse_filing_as_of_variants() -> None:
    assert parse_filing_as_of(None) is None
    assert parse_filing_as_of("2025-03-15") == datetime(
        2025, 3, 15, 23, 59, 59, 999999, tzinfo=UTC
    )
    parsed = parse_filing_as_of("2025-03-15T16:30:00Z")
    assert parsed == datetime(2025, 3, 15, 16, 30, 0, tzinfo=UTC)

    with pytest.raises(ValueError, match="timezone-aware"):
        parse_filing_as_of("2025-03-15T16:30:00")

    with pytest.raises(ValueError, match="empty"):
        parse_filing_as_of("   ")


def test_get_universe_filter_preserves_none_defaults() -> None:
    filt = get_universe_filter(
        exchanges=None,
        security_types=None,
        currencies=None,
        countries=None,
        grain=UniverseGrain.LISTING,
        require_active_ticker=False,
        preferred_exchanges=None,
    )
    assert filt.exchanges is None
    assert filt.security_types is None
    assert filt.currencies is None
    assert filt.countries is None
    assert filt.preferred_exchanges is None
    assert filt.grain == UniverseGrain.LISTING
    assert filt.require_active_ticker is False
