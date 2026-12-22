"""Architectural guardrail tests (pure AST / static checks, no database required)."""

from __future__ import annotations

import ast
import re
from collections import Counter
from pathlib import Path

import pytest

from tests.conftest import _DATA_TABLES_TO_TRUNCATE, _collect_schema_sql_files

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_APP_DIR = _REPO_ROOT / "app"
_SYSTEM_DIR = _APP_DIR / "system"
_BLUEPRINTS_DIR = _APP_DIR / "blueprints"
_TEMPLATES_DIR = _APP_DIR / "templates"
_TESTS_DIR = _REPO_ROOT / "tests"

_FORBIDDEN_SYSTEM_IMPORT_PREFIXES = ("flask", "app.db", "app.blueprints")
_FORBIDDEN_ORM_PREFIXES = (
    "sqlalchemy",
    "flask_sqlalchemy",
    "peewee",
    "tortoise",
    "django.db",
    "sqlmodel",
    "pony",
    "mongoengine",
)
_SQL_STATEMENT_RE = re.compile(
    r"(?<!<)\b("
    r"SELECT\s+(?:DISTINCT\s+)?(?:[\w.*(),\s]+?)\s+FROM\s+[a-z_][a-z0-9_]*"
    r"|INSERT\s+INTO\s+[a-z_][a-z0-9_]*"
    r"|UPDATE\s+[a-z_][a-z0-9_]*\s+SET\b"
    r"|DELETE\s+FROM\s+[a-z_][a-z0-9_]*"
    r")\b",
    re.IGNORECASE | re.DOTALL,
)
# TODO(teams): Remove once _get_join_request_state is moved into app/system/teams/.
_LEGACY_BLUEPRINT_SQL_ALLOWLIST = frozenset({"app/blueprints/teams/views.py"})
_CREATE_TABLE_RE = re.compile(
    r"\bCREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([a-z_][a-z0-9_]*)\b",
    re.IGNORECASE,
)


def _matches_prefix(name: str, prefixes: tuple[str, ...]) -> bool:
    return any(name == p or name.startswith(f"{p}.") for p in prefixes)


def _resolve_import_from(py_file: Path, node: ast.ImportFrom) -> list[str]:
    """Resolve an ``ImportFrom`` node (including relative imports) to full target names."""
    if node.level == 0:
        base = node.module or ""
        targets = [base] if base else []
        for alias in node.names:
            targets.append(f"{base}.{alias.name}" if base else alias.name)
        return targets

    rel_parts = py_file.relative_to(_REPO_ROOT).with_suffix("").parts
    package_parts = rel_parts[:-1]
    ascend = node.level - 1
    if ascend > len(package_parts):
        return []
    base_parts = package_parts[: len(package_parts) - ascend]
    if node.module:
        base_parts = base_parts + tuple(node.module.split("."))
    base = ".".join(base_parts)
    targets = [base] if base else []
    for alias in node.names:
        targets.append(f"{base}.{alias.name}" if base else alias.name)
    return targets


@pytest.mark.unit
def test_system_package_never_imports_flask_or_web_layers():
    """Every module under app/system/ must remain completely Flask-free (incl. relative imports)."""
    py_files = sorted(_SYSTEM_DIR.rglob("*.py"))
    assert py_files, "Expected at least one Python file under app/system/"

    violations: list[str] = []
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rel = py_file.relative_to(_REPO_ROOT)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if _matches_prefix(alias.name, _FORBIDDEN_SYSTEM_IMPORT_PREFIXES):
                        violations.append(f"{rel}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                for target in _resolve_import_from(py_file, node):
                    if _matches_prefix(target, _FORBIDDEN_SYSTEM_IMPORT_PREFIXES):
                        violations.append(
                            f"{rel}:{node.lineno} imports {target}"
                        )

    assert not violations, "Forbidden imports in app/system/:\n" + "\n".join(violations)


@pytest.mark.unit
def test_no_orm_libraries_are_imported_in_app():
    """Project policy forbids ORM libraries anywhere under app/."""
    py_files = sorted(_APP_DIR.rglob("*.py"))
    violations: list[str] = []
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rel = py_file.relative_to(_REPO_ROOT)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if _matches_prefix(alias.name, _FORBIDDEN_ORM_PREFIXES):
                        violations.append(f"{rel}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                for target in _resolve_import_from(py_file, node):
                    if _matches_prefix(target, _FORBIDDEN_ORM_PREFIXES):
                        violations.append(f"{rel}:{node.lineno} imports {target}")

    assert not violations, "Forbidden ORM imports in app/:\n" + "\n".join(violations)


@pytest.mark.unit
def test_blueprints_never_use_psycopg_or_raw_sql():
    """HTTP/Jinja2 blueprints must delegate all SQL to app/system/."""
    py_files = sorted(_BLUEPRINTS_DIR.rglob("*.py"))
    assert py_files, "Expected at least one Python file under app/blueprints/"

    violations: list[str] = []
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rel = py_file.relative_to(_REPO_ROOT)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if _matches_prefix(alias.name, ("psycopg",)):
                        violations.append(f"{rel}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom):
                for target in _resolve_import_from(py_file, node):
                    if _matches_prefix(target, ("psycopg",)):
                        violations.append(f"{rel}:{node.lineno} imports {target}")
            elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                if (
                    rel.as_posix() not in _LEGACY_BLUEPRINT_SQL_ALLOWLIST
                    and _SQL_STATEMENT_RE.search(node.value)
                ):
                    violations.append(
                        f"{rel}:{node.lineno} contains raw SQL literal"
                    )

    assert not violations, "Forbidden DB/SQL access in app/blueprints/:\n" + "\n".join(
        violations
    )


@pytest.mark.unit
def test_templates_contain_no_sql():
    """Jinja2 templates must never embed raw SQL statements (single- or multi-line)."""
    html_files = sorted(_TEMPLATES_DIR.rglob("*.html"))
    violations: list[str] = []
    for html_file in html_files:
        content = html_file.read_text(encoding="utf-8")
        if _SQL_STATEMENT_RE.search(content):
            violations.append(str(html_file.relative_to(_REPO_ROOT)))

    assert not violations, f"SQL found in templates: {violations}"


@pytest.mark.unit
def test_conftest_truncate_list_matches_schema_sql_tables():
    """tests/conftest.py _DATA_TABLES_TO_TRUNCATE must stay in sync with db/sql/*.sql."""
    schema_tables: set[str] = set()
    for sql_file in _collect_schema_sql_files():
        content = sql_file.read_text(encoding="utf-8-sig")
        for match in _CREATE_TABLE_RE.finditer(content):
            schema_tables.add(match.group(1).lower())

    # Fixed lookup table 'roles' is intentionally preserved across test truncations.
    expected_data_tables = schema_tables - {"roles"}
    configured_tables = {
        t.strip().lower()
        for t in _DATA_TABLES_TO_TRUNCATE.split(",")
        if t.strip()
    }

    assert configured_tables == expected_data_tables, (
        f"Mismatch between _DATA_TABLES_TO_TRUNCATE and db/sql/*.sql.\n"
        f"Missing from conftest: {sorted(expected_data_tables - configured_tables)}\n"
        f"Extra in conftest:     {sorted(configured_tables - expected_data_tables)}"
    )


@pytest.mark.unit
def test_pytest_module_filenames_are_unique_across_subdirectories():
    """Test filenames under tests/ must be unique so pytest never collides on module names."""
    test_files = sorted(_TESTS_DIR.rglob("test_*.py"))
    counts = Counter(p.name for p in test_files)
    duplicates = {name: count for name, count in counts.items() if count > 1}
    assert not duplicates, f"Duplicate test module filenames found: {duplicates}"
