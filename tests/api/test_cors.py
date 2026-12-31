"""Unit tests for configurable CORS settings and outermost CORSMiddleware behavior."""

from __future__ import annotations

import httpx
import pytest

from sw.api.errors import PROBLEM_MEDIA_TYPE
from sw.api.main import create_app
from sw.core.config import Settings


def _exposed_headers(resp: httpx.Response) -> set[str]:
    raw = resp.headers.get("access-control-expose-headers", "")
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


def test_settings_effective_cors_origins_defaults_and_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CORS_ALLOW_ORIGINS", raising=False)

    dev = Settings(app_env="development", _env_file=None)
    assert dev.effective_cors_origins == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ]
    assert dev.cors_allow_credentials is False

    prod = Settings(app_env="production", _env_file=None)
    assert prod.effective_cors_origins == []

    dev_disabled = Settings(app_env="development", cors_allow_origins=[], _env_file=None)
    assert dev_disabled.effective_cors_origins == []

    monkeypatch.setenv("CORS_ALLOW_ORIGINS", '["https://app.example.com", "https://admin.example.com"]')
    prod_json = Settings(app_env="production", _env_file=None)
    assert prod_json.effective_cors_origins == [
        "https://app.example.com",
        "https://admin.example.com",
    ]

    monkeypatch.setenv("CORS_ALLOW_ORIGINS", "https://one.example.com, https://two.example.com")
    prod_csv = Settings(app_env="production", _env_file=None)
    assert prod_csv.effective_cors_origins == [
        "https://one.example.com",
        "https://two.example.com",
    ]

    monkeypatch.setenv("CORS_ALLOW_ORIGINS", "")
    dev_empty_env = Settings(app_env="development", _env_file=None)
    assert dev_empty_env.effective_cors_origins == []


async def test_cors_dev_defaults_allow_vite_origins_and_expose_headers() -> None:
    app = create_app(settings=Settings(app_env="development", _env_file=None))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # Preflight OPTIONS for allowed origin
        preflight = await client.options(
            "/api/v1/issuers/summaries",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Headers": "Content-Type, Authorization, X-Request-ID",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == "http://localhost:5173"
        allowed_methods = {
            m.strip().upper()
            for m in preflight.headers["access-control-allow-methods"].split(",")
        }
        assert {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}.issubset(allowed_methods)
        allowed_headers = {
            h.strip().lower()
            for h in preflight.headers["access-control-allow-headers"].split(",")
        }
        assert {"content-type", "authorization", "x-request-id"}.issubset(allowed_headers)

        # Cross-origin GET for both default dev origins exposes X-Request-ID and X-Total-Count
        for origin in ("http://localhost:5173", "http://127.0.0.1:5173"):
            resp = await client.get("/", headers={"Origin": origin})
            assert resp.status_code == 200
            assert resp.headers["access-control-allow-origin"] == origin
            assert "x-request-id" in resp.headers
            assert {"x-request-id", "x-total-count"}.issubset(_exposed_headers(resp))

        # Disallowed origin receives no CORS allow header
        disallowed_get = await client.get("/", headers={"Origin": "https://evil.example.com"})
        assert disallowed_get.status_code == 200
        assert "access-control-allow-origin" not in disallowed_get.headers

        disallowed_opt = await client.options(
            "/api/v1/issuers",
            headers={
                "Origin": "https://evil.example.com",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert disallowed_opt.status_code == 400
        assert "access-control-allow-origin" not in disallowed_opt.headers


async def test_cors_headers_present_on_rfc9457_error_responses() -> None:
    """CORSMiddleware must execute outermost so 4xx RFC 9457 responses carry CORS headers."""
    app = create_app(settings=Settings(app_env="development", _env_file=None))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        # 404 Not Found -> RFC 9457 ProblemDetail + CORS headers
        not_found = await client.get(
            "/api/v1/does-not-exist",
            headers={"Origin": "http://localhost:5173", "X-Request-ID": "cors-404-req"},
        )
        assert not_found.status_code == 404
        assert not_found.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        assert not_found.headers["x-request-id"] == "cors-404-req"
        assert not_found.headers["access-control-allow-origin"] == "http://localhost:5173"
        assert {"x-request-id", "x-total-count"}.issubset(_exposed_headers(not_found))

        # 422 Validation Error -> RFC 9457 ProblemDetail + CORS headers
        invalid = await client.get(
            "/api/v1/issuers/not-a-uuid",
            headers={"Origin": "http://localhost:5173"},
        )
        assert invalid.status_code == 422
        assert invalid.headers["content-type"].startswith(PROBLEM_MEDIA_TYPE)
        assert invalid.headers["access-control-allow-origin"] == "http://localhost:5173"
        assert {"x-request-id", "x-total-count"}.issubset(_exposed_headers(invalid))


async def test_cors_disabled_by_default_in_production_and_supports_explicit_allowlist() -> None:
    prod_default = create_app(settings=Settings(app_env="production", _env_file=None))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=prod_default),
        base_url="http://test",
    ) as client:
        resp = await client.get("/", headers={"Origin": "http://localhost:5173"})
        assert resp.status_code == 200
        assert "access-control-allow-origin" not in resp.headers

    prod_explicit = create_app(
        settings=Settings(
            app_env="production",
            cors_allow_origins=["https://research.dilligence.io"],
            cors_allow_credentials=True,
            _env_file=None,
        )
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=prod_explicit),
        base_url="http://test",
    ) as client:
        allowed = await client.get("/", headers={"Origin": "https://research.dilligence.io"})
        assert allowed.status_code == 200
        assert allowed.headers["access-control-allow-origin"] == "https://research.dilligence.io"
        assert allowed.headers["access-control-allow-credentials"] == "true"
        assert {"x-request-id", "x-total-count"}.issubset(_exposed_headers(allowed))

        blocked = await client.get("/", headers={"Origin": "http://localhost:5173"})
        assert blocked.status_code == 200
        assert "access-control-allow-origin" not in blocked.headers
