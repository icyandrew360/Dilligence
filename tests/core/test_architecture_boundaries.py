"""AST-based architectural import-boundary enforcement across sw.* packages."""

from __future__ import annotations

import ast
from pathlib import Path

from sw.core.config import PROJECT_ROOT

SW_ROOT = PROJECT_ROOT / "sw"


def _imported_modules(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
    return imports


def _matches_prefix(module_name: str, forbidden_prefix: str) -> bool:
    return module_name == forbidden_prefix or module_name.startswith(f"{forbidden_prefix}.")


def _collect_violations(
    package_dir: Path,
    forbidden_prefixes: tuple[str, ...],
    *,
    exclude_filenames: frozenset[str] = frozenset(),
) -> list[str]:
    violations: list[str] = []
    for py_file in sorted(package_dir.rglob("*.py")):
        if py_file.name in exclude_filenames:
            continue
        rel = py_file.relative_to(PROJECT_ROOT).as_posix()
        for mod in sorted(_imported_modules(py_file)):
            for prefix in forbidden_prefixes:
                if _matches_prefix(mod, prefix):
                    violations.append(f"{rel} imports forbidden module {mod!r}")
    return violations


def test_core_has_no_domain_or_delivery_dependencies() -> None:
    violations = _collect_violations(
        SW_ROOT / "core",
        ("sw.security_master", "sw.api", "sw.cli", "fastapi", "starlette"),
    )
    assert violations == []


def test_core_audit_does_not_depend_on_core_ingestion() -> None:
    violations = _collect_violations(
        SW_ROOT / "core" / "audit",
        ("sw.core.ingestion", "aiohttp"),
    )
    assert violations == []


def test_security_master_domain_is_pure() -> None:
    """Domain layer must contain pure business vocabulary and policies (zero SQL/DB/HTTP)."""
    violations = _collect_violations(
        SW_ROOT / "security_master" / "domain",
        (
            "psycopg",
            "psycopg_pool",
            "clickhouse_connect",
            "aiohttp",
            "fastapi",
            "starlette",
            "sw.core.database",
            "sw.core.audit",
            "sw.core.ingestion",
            "sw.security_master.persistence",
            "sw.security_master.application",
            "sw.security_master.ingestion",
            "sw.api",
            "sw.cli",
        ),
    )
    assert violations == []


def test_security_master_persistence_does_not_depend_on_higher_layers() -> None:
    violations = _collect_violations(
        SW_ROOT / "security_master" / "persistence",
        (
            "sw.security_master.application",
            "sw.security_master.ingestion",
            "sw.api",
            "sw.cli",
            "aiohttp",
            "fastapi",
            "starlette",
        ),
    )
    assert violations == []


def test_security_master_application_is_psycopg_and_ingestion_free() -> None:
    """Application layer orchestrates use cases with zero psycopg, HTTP, ingestion, or API imports."""
    violations = _collect_violations(
        SW_ROOT / "security_master" / "application",
        (
            "psycopg",
            "psycopg_pool",
            "sw.core.ingestion",
            "sw.security_master.ingestion",
            "sw.api",
            "sw.cli",
            "aiohttp",
            "fastapi",
            "starlette",
        ),
    )
    assert violations == []


def test_security_master_ingestion_does_not_depend_on_api_or_cli() -> None:
    """Ingestion modules must not depend on HTTP delivery (sw.api) or sw.cli (except __main__ shim)."""
    violations = _collect_violations(
        SW_ROOT / "security_master" / "ingestion",
        ("sw.api", "fastapi", "starlette"),
    )
    violations.extend(
        _collect_violations(
            SW_ROOT / "security_master" / "ingestion",
            ("sw.cli",),
            exclude_filenames=frozenset({"__main__.py"}),
        )
    )
    assert violations == []


def test_api_does_not_depend_on_psycopg_ingestion_or_cli() -> None:
    violations = _collect_violations(
        SW_ROOT / "api",
        (
            "psycopg",
            "psycopg_pool",
            "sw.core.ingestion",
            "sw.security_master.ingestion",
            "sw.cli",
        ),
    )
    assert violations == []


def test_production_code_does_not_import_tests_or_pytest() -> None:
    violations = _collect_violations(
        SW_ROOT,
        ("tests", "pytest", "pytest_asyncio"),
    )
    assert violations == []
