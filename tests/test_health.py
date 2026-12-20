"""Unit tests for the FastAPI health, root, and injected DatabaseManager lifespan."""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from sw.api.main import create_app
from sw.security_master.database.db import get_db


class _FakeDB:
    def __init__(self, *, healthy: bool = True) -> None:
        self.healthy = healthy
        self.connected = False
        self.closed = False
        self.postgres = object()

    async def connect(self) -> None:
        self.connected = True

    async def close(self) -> None:
        self.closed = True

    async def health(self) -> dict[str, Any]:
        if self.healthy:
            return {
                "status": "ok",
                "services": {
                    "postgres": {"ok": True, "latency_ms": 1.2},
                    "clickhouse": {"ok": True, "latency_ms": 2.4},
                },
            }
        return {
            "status": "degraded",
            "services": {
                "postgres": {"ok": True, "latency_ms": 1.2},
                "clickhouse": {
                    "ok": False,
                    "latency_ms": 5.0,
                    "error": "connection refused",
                },
            },
        }


def test_root_endpoint_and_request_id_header() -> None:
    app = create_app()
    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200
    assert resp.headers.get("x-request-id")
    body = resp.json()
    assert body["service"] == "dilligence"
    assert body["health"] == "/health"


def test_health_ok() -> None:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: _FakeDB(healthy=True)
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_health_degraded() -> None:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: _FakeDB(healthy=False)
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["services"]["clickhouse"]["ok"] is False


def test_create_app_with_injected_database_exercises_lifespan() -> None:
    fake_db = _FakeDB(healthy=True)
    app = create_app(database=fake_db)  # type: ignore[arg-type]
    assert fake_db.connected is False
    assert fake_db.closed is False

    with TestClient(app) as client:
        assert fake_db.connected is True
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"

    assert fake_db.closed is True
