"""Root pytest hooks for automatic integration marker classification."""

from __future__ import annotations

import pytest

_DB_FIXTURE_NAMES = frozenset(
    {"db_conn", "uow", "postgres_client", "api_app", "client", "ingestion_env"}
)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Automatically tag any test requesting a live PostgreSQL fixture as integration."""
    for item in items:
        fixture_names = getattr(item, "fixturenames", ())
        if any(
            name in _DB_FIXTURE_NAMES for name in fixture_names
        ) and not item.get_closest_marker("integration"):
            item.add_marker(pytest.mark.integration)
