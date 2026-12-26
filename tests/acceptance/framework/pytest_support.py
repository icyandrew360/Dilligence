"""Reusable pytest fixture factories and hooks for feature acceptance suites."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.acceptance.framework.db import DEFAULT_POSTGRES_INIT_DIR, PostgresTemplateManager


def should_keep_db_on_failure() -> bool:
    """Return True when ACCEPTANCE_KEEP_DB_ON_FAILURE is enabled in the environment."""
    return os.getenv("ACCEPTANCE_KEEP_DB_ON_FAILURE", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def make_postgres_template_fixture(
    *,
    init_dir: Path = DEFAULT_POSTGRES_INIT_DIR,
    extra_sql_files: tuple[Path, ...] = (),
) -> Any:
    """Build a session-scoped sync pytest fixture yielding a migrated ``PostgresTemplateManager``."""

    @pytest.fixture(scope="session")
    def acceptance_pg_template() -> Iterator[PostgresTemplateManager]:
        with PostgresTemplateManager(
            init_dir=init_dir,
            extra_sql_files=extra_sql_files,
        ) as template:
            yield template

    return acceptance_pg_template


def test_call_failed(request: pytest.FixtureRequest) -> bool:
    """Check whether the current pytest item failed during its call phase."""
    rep = getattr(request.node, "rep_call", None)
    return bool(rep is not None and rep.failed)


def install_failure_report_hook(item: Any, call: Any, rep: Any) -> None:
    """Attach phase report attributes (rep_setup/rep_call/rep_teardown) to pytest items."""
    _ = call
    setattr(item, f"rep_{rep.when}", rep)
