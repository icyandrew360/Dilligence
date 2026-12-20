"""Unit tests for the FastAPI health and root endpoints."""

from fastapi.testclient import TestClient

from sw.api.main import create_app
from sw.security_master.database.db import get_db


class _HealthyDB:
    async def health(self) -> dict:
        return {
            "status": "ok",
            "services": {
                "postgres": {"ok": True, "latency_ms": 1.2},
                "clickhouse": {"ok": True, "latency_ms": 2.4},
            },
        }


class _DegradedDB:
    async def health(self) -> dict:
        return {
            "status": "degraded",
            "services": {
                "postgres": {"ok": True, "latency_ms": 1.2},
                "clickhouse": {"ok": False, "latency_ms": 5.0, "error": "connection refused"},
            },
        }


def test_root_endpoint() -> None:
    app = create_app()
    client = TestClient(app)
    resp = client.get("/")
    assert resp.status_code == 200
    body = resp.json()
    assert body["service"] == "dilligence"
    assert body["health"] == "/health"


def test_health_ok() -> None:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: _HealthyDB()
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_health_degraded() -> None:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: _DegradedDB()
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 503
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["services"]["clickhouse"]["ok"] is False
