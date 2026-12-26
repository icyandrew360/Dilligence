"""Offline unit tests for tests.acceptance.framework reusable primitives (no PostgreSQL required)."""

from __future__ import annotations

import aiohttp
import pytest
from aiohttp import web
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from sw.core.config import Settings
from sw.core.database.manager import DatabaseManager
from tests.acceptance.framework.api_client import AcceptanceApiClient
from tests.acceptance.framework.db import (
    _assert_safe_acceptance_db_name,
    resolve_acceptance_settings,
)
from tests.acceptance.framework.http_fake import FakeHttpServer, conditional_bytes_response


async def test_fake_http_server_routes_etag_fault_injection_and_spy() -> None:
    server = FakeHttpServer(name="unit_fake")

    async def handle_items(request: web.Request) -> web.Response:
        return conditional_bytes_response(
            request,
            b'{"items":[1,2,3]}',
            etag='"v1"',
        )

    async def handle_echo(request: web.Request) -> web.Response:
        payload = await request.json()
        return web.json_response({"echo": payload}, status=201)

    server.add_get("/items", handle_items)
    server.add_post("/echo", handle_echo)
    server.inject_fault(
        "GET",
        r"/items",
        status=429,
        body="slow down",
        headers={"Retry-After": "0.01"},
        times=1,
    )

    async with server, aiohttp.ClientSession() as session:
        # 1st call hits injected 429 fault
        async with session.get(f"{server.base_url}/items") as r1:
            assert r1.status == 429
            assert r1.headers["Retry-After"] == "0.01"

        # 2nd call hits normal route with ETag
        async with session.get(f"{server.base_url}/items", headers={"X-Test": "ok"}) as r2:
            assert r2.status == 200
            assert r2.headers["ETag"] == '"v1"'
            assert await r2.json() == {"items": [1, 2, 3]}

        # 3rd call with matching If-None-Match returns 304 Not Modified
        async with session.get(
            f"{server.base_url}/items",
            headers={"If-None-Match": '"v1"'},
        ) as r3:
            assert r3.status == 304

        # POST JSON recording
        async with session.post(f"{server.base_url}/echo", json={"k": "v"}) as r4:
            assert r4.status == 201
            assert await r4.json() == {"echo": {"k": "v"}}

        assert server.request_count(method="GET", path="/items") == 3
        server.assert_requested("POST", "/echo", min_count=1)
        assert server.matching_requests(method="POST", path="/echo")[0].json_body() == {"k": "v"}
        server.assert_no_unexpected_requests()

        # Unregistered route returns 500 and is tracked as unexpected
        async with session.get(f"{server.base_url}/does-not-exist") as r5:
            assert r5.status == 500
        with pytest.raises(AssertionError, match="unexpected"):
            server.assert_no_unexpected_requests()

        server.clear_requests()
        server.assert_no_requests()


def test_acceptance_db_safety_and_settings_override(monkeypatch: pytest.MonkeyPatch) -> None:
    _assert_safe_acceptance_db_name("dilligence_acc_tpl_abcdef1234")
    _assert_safe_acceptance_db_name("dilligence_acc_test_1234abcd")

    for unsafe in ("dilligence", "postgres", "dilligence_acc_BAD", "dilligence_acc_;DROP"):
        with pytest.raises(ValueError, match="Refusing"):
            _assert_safe_acceptance_db_name(unsafe)

    monkeypatch.setenv("TEST_POSTGRES_DSN", "postgresql://u1:p%40ss@dbhost:5439/custom_db")
    monkeypatch.delenv("TEST_POSTGRES_DB", raising=False)
    resolved = resolve_acceptance_settings(Settings())
    assert resolved.postgres_host == "dbhost"
    assert resolved.postgres_port == 5439
    assert resolved.postgres_user == "u1"
    assert resolved.postgres_password == "p@ss"
    assert resolved.postgres_db == "custom_db"

    monkeypatch.setenv("TEST_POSTGRES_DB", "override_db")
    resolved2 = resolve_acceptance_settings(Settings())
    assert resolved2.postgres_db == "override_db"


async def test_acceptance_api_client_assertions_without_postgres() -> None:
    def _mini_app(_db: DatabaseManager) -> FastAPI:
        app = FastAPI()

        @app.get("/ok")
        async def ok() -> JSONResponse:
            return JSONResponse({"ok": True}, headers={"X-Request-ID": "req-123"})

        @app.get("/problem")
        async def problem() -> JSONResponse:
            return JSONResponse(
                status_code=409,
                media_type="application/problem+json",
                headers={"X-Request-ID": "req-456"},
                content={
                    "type": "urn:dilligence:error:ambiguous_resolution",
                    "title": "Conflict",
                    "status": 409,
                    "detail": "Multiple matches",
                    "code": "ambiguous_resolution",
                    "instance": "urn:dilligence:request:req-456",
                    "matches": [{"exchange": "XNAS"}, {"exchange": "XNYS"}],
                },
            )

        return app

    async with AcceptanceApiClient(_mini_app, Settings(), transport="asgi") as api:
        data = await api.get_json("/ok")
        assert data == {"ok": True}

        resp = await api.get("/problem")
        body = api.assert_problem(
            resp,
            status=409,
            code="ambiguous_resolution",
            detail_contains="Multiple",
            require_matches=True,
        )
        assert len(body["matches"]) == 2
