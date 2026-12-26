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


def _collect_violations(package_dir: Path, forbidden_prefixes: tuple[str, ...]) -> list[str]:
    violations: list[str] = []
    for py_file in sorted(package_dir.rglob("*.py")):
        rel = py_file.relative_to(PROJECT_ROOT).as_posix()
        for mod in sorted(_imported_modules(py_file)):
            for prefix in forbidden_prefixes:
                if _matches_prefix(mod, prefix):
                    violations.append(f"{rel} imports forbidden module {mod!r}")
    return violations


def test_core_has_no_domain_or_api_dependencies() -> None:
    violations = _collect_violations(
        SW_ROOT / "core",
        ("sw.security_master", "sw.api"),
    )
    assert violations == []


def test_security_master_domain_does_not_depend_on_services_ingestion_or_api() -> None:
    violations = _collect_violations(
        SW_ROOT / "security_master" / "domain",
        (
            "sw.security_master.services",
            "sw.security_master.ingestion",
            "sw.api",
        ),
    )
    assert violations == []


def test_security_master_services_do_not_depend_on_ingestion_or_api() -> None:
    violations = _collect_violations(
        SW_ROOT / "security_master" / "services",
        ("sw.security_master.ingestion", "sw.api"),
    )
    assert violations == []


def test_api_does_not_depend_on_security_master_ingestion() -> None:
    violations = _collect_violations(
        SW_ROOT / "api",
        ("sw.security_master.ingestion",),
    )
    assert violations == []


def test_production_code_does_not_import_acceptance_packages() -> None:
    violations: list[str] = []
    for py_file in sorted(SW_ROOT.rglob("*.py")):
        rel_parts = py_file.relative_to(SW_ROOT).parts
        if "acceptance" in rel_parts:
            continue
        rel = py_file.relative_to(PROJECT_ROOT).as_posix()
        for mod in sorted(_imported_modules(py_file)):
            parts = mod.split(".")
            if "acceptance" in parts and parts[0] == "sw":
                violations.append(f"{rel} imports acceptance module {mod!r}")
    assert violations == []
