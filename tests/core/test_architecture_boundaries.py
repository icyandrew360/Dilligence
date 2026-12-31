"""AST-based architectural import-boundary enforcement across all sw.* packages."""

from __future__ import annotations

import ast
from pathlib import Path

from sw.core.config import PROJECT_ROOT

SW_ROOT = PROJECT_ROOT / "sw"
PLATFORM_SUBPACKAGES = frozenset({"core", "api", "cli"})


def _discover_domain_packages() -> tuple[str, ...]:
    """Return sorted names of all vertical domain packages under sw/ (e.g., security_master)."""
    domains = sorted(
        p.name
        for p in SW_ROOT.iterdir()
        if p.is_dir()
        and p.name not in PLATFORM_SUBPACKAGES
        and not p.name.startswith((".", "_"))
        and (p / "__init__.py").exists()
    )
    assert "security_master" in domains, "Expected sw.security_master domain package to exist"
    return tuple(domains)


def _package_parts_for_file(py_file: Path) -> list[str]:
    """Return the enclosing Python package path parts for a module file."""
    rel = py_file.relative_to(PROJECT_ROOT)
    return list(rel.with_suffix("").parts)[:-1]


def _resolve_import_from(py_file: Path, node: ast.ImportFrom) -> str | None:
    """Resolve both absolute and relative `from ... import ...` targets to dotted module names."""
    if node.level == 0:
        return node.module
    pkg_parts = _package_parts_for_file(py_file)
    up = node.level - 1
    base_parts = pkg_parts[: len(pkg_parts) - up] if up > 0 else list(pkg_parts)
    if node.module:
        return ".".join([*base_parts, node.module])
    return ".".join(base_parts) if base_parts else None


def _imported_modules(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            resolved = _resolve_import_from(py_file, node)
            if resolved:
                imports.add(resolved)
                for alias in node.names:
                    if alias.name != "*":
                        imports.add(f"{resolved}.{alias.name}")
    return imports


def _matches_prefix(module_name: str, forbidden_prefix: str) -> bool:
    return module_name == forbidden_prefix or module_name.startswith(f"{forbidden_prefix}.")


def _collect_violations_for_files(
    py_files: list[Path],
    forbidden_prefixes: tuple[str, ...],
    *,
    exclude_filenames: frozenset[str] = frozenset(),
) -> list[str]:
    violations: list[str] = []
    for py_file in py_files:
        if py_file.name in exclude_filenames:
            continue
        rel = py_file.relative_to(PROJECT_ROOT).as_posix()
        for mod in sorted(_imported_modules(py_file)):
            for prefix in forbidden_prefixes:
                if _matches_prefix(mod, prefix):
                    violations.append(f"{rel} imports forbidden module {mod!r}")
    return violations


def _collect_violations(
    package_dir: Path,
    forbidden_prefixes: tuple[str, ...],
    *,
    exclude_filenames: frozenset[str] = frozenset(),
) -> list[str]:
    if not package_dir.exists():
        return []
    return _collect_violations_for_files(
        sorted(package_dir.rglob("*.py")),
        forbidden_prefixes,
        exclude_filenames=exclude_filenames,
    )


def test_core_has_no_domain_or_delivery_dependencies() -> None:
    """sw.core must remain domain- and delivery-agnostic."""
    domain_prefixes = tuple(f"sw.{domain}" for domain in _discover_domain_packages())
    violations = _collect_violations(
        SW_ROOT / "core",
        (*domain_prefixes, "sw.api", "sw.cli", "fastapi", "starlette"),
    )
    assert violations == []


def test_core_audit_does_not_depend_on_core_ingestion() -> None:
    """Run/quarantine audit primitives must not depend on HTTP/raw-store ingestion."""
    violations = _collect_violations(
        SW_ROOT / "core" / "audit",
        ("sw.core.ingestion", "aiohttp"),
    )
    assert violations == []


def test_domain_layers_are_pure() -> None:
    """sw.<domain>.domain must contain pure business vocabulary and policies (zero SQL/DB/HTTP)."""
    violations: list[str] = []
    for domain in _discover_domain_packages():
        violations.extend(
            _collect_violations(
                SW_ROOT / domain / "domain",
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
                    f"sw.{domain}.persistence",
                    f"sw.{domain}.application",
                    f"sw.{domain}.ingestion",
                    "sw.api",
                    "sw.cli",
                ),
            )
        )
    assert violations == []


def test_persistence_layers_do_not_depend_on_higher_layers() -> None:
    """sw.<domain>.persistence may only depend downward on domain and sw.core."""
    violations: list[str] = []
    for domain in _discover_domain_packages():
        violations.extend(
            _collect_violations(
                SW_ROOT / domain / "persistence",
                (
                    f"sw.{domain}.application",
                    f"sw.{domain}.ingestion",
                    "sw.api",
                    "sw.cli",
                    "aiohttp",
                    "fastapi",
                    "starlette",
                ),
            )
        )
    assert violations == []


def test_application_layers_are_psycopg_and_ingestion_free() -> None:
    """sw.<domain>.application orchestrates use cases with zero psycopg, ingestion, or API imports."""
    violations: list[str] = []
    for domain in _discover_domain_packages():
        violations.extend(
            _collect_violations(
                SW_ROOT / domain / "application",
                (
                    "psycopg",
                    "psycopg_pool",
                    "clickhouse_connect",
                    "sw.core.ingestion",
                    f"sw.{domain}.ingestion",
                    "sw.api",
                    "sw.cli",
                    "aiohttp",
                    "fastapi",
                    "starlette",
                ),
            )
        )
    assert violations == []


def test_ingestion_layers_do_not_depend_on_api_or_cli() -> None:
    """Ingestion modules must not depend on HTTP delivery (sw.api) or sw.cli (except __main__ shim)."""
    violations: list[str] = []
    for domain in _discover_domain_packages():
        ingestion_dir = SW_ROOT / domain / "ingestion"
        violations.extend(
            _collect_violations(
                ingestion_dir,
                ("sw.api", "fastapi", "starlette"),
            )
        )
        violations.extend(
            _collect_violations(
                ingestion_dir,
                ("sw.cli",),
                exclude_filenames=frozenset({"__main__.py"}),
            )
        )
    assert violations == []


def test_api_enforces_service_only_routing_and_no_infra_leaks() -> None:
    """sw.api must not import psycopg, ingestion, CLI, or domain persistence layers."""
    domains = _discover_domain_packages()
    forbidden = (
        "psycopg",
        "psycopg_pool",
        "clickhouse_connect",
        "sw.core.ingestion",
        "sw.cli",
        *(f"sw.{domain}.ingestion" for domain in domains),
        *(f"sw.{domain}.persistence" for domain in domains),
    )
    violations = _collect_violations(SW_ROOT / "api", forbidden)
    assert violations == []


def test_api_platform_core_is_domain_agnostic() -> None:
    """Shared sw.api root modules must remain free of vertical domain imports."""
    domain_prefixes = tuple(f"sw.{domain}" for domain in _discover_domain_packages())
    core_api_files = [
        SW_ROOT / "api" / "errors.py",
        SW_ROOT / "api" / "middleware.py",
        SW_ROOT / "api" / "dependencies" / "__init__.py",
        SW_ROOT / "api" / "dependencies" / "common.py",
        SW_ROOT / "api" / "schemas" / "__init__.py",
        SW_ROOT / "api" / "schemas" / "common.py",
        SW_ROOT / "api" / "routes" / "health.py",
    ]
    violations = _collect_violations_for_files(core_api_files, domain_prefixes)
    assert violations == []


def test_api_schemas_do_not_subclass_domain_or_dto_models() -> None:
    """HTTP transport schemas must subclass ApiRequestModel/ApiPatchModel/ApiResponseModel."""
    domains = _discover_domain_packages()
    model_prefixes = (
        *(f"sw.{domain}.domain.models" for domain in domains),
        *(f"sw.{domain}.application.dto" for domain in domains),
    )
    violations: list[str] = []
    for py_file in sorted((SW_ROOT / "api" / "schemas").rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        domain_imported_symbols: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                resolved = _resolve_import_from(py_file, node)
                if resolved and any(_matches_prefix(resolved, p) for p in model_prefixes):
                    for alias in node.names:
                        domain_imported_symbols.add(alias.asname or alias.name)
        rel = py_file.relative_to(PROJECT_ROOT).as_posix()
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    base_name = base.id if isinstance(base, ast.Name) else None
                    if base_name in domain_imported_symbols:
                        violations.append(
                            f"{rel}: class {node.name} directly subclasses domain/DTO model {base_name!r}"
                        )
    assert violations == []


def test_production_code_does_not_import_tests_or_pytest() -> None:
    """No production module under sw/ may import pytest or test packages."""
    violations = _collect_violations(
        SW_ROOT,
        ("tests", "pytest", "pytest_asyncio"),
    )
    assert violations == []
