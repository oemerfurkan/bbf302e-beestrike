"""Architectural guardrail tests (pure AST / static checks, no database required)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_SYSTEM_DIR = _REPO_ROOT / "app" / "system"
_TEMPLATES_DIR = _REPO_ROOT / "app" / "templates"

_FORBIDDEN_SYSTEM_IMPORT_PREFIXES = ("flask", "app.db", "app.blueprints")
_TEMPLATE_SQL_RE = re.compile(
    r"\b(SELECT\s+.+\s+FROM|INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b",
    re.IGNORECASE,
)


@pytest.mark.unit
def test_system_package_never_imports_flask_or_web_layers():
    """Every module under app/system/ must remain completely Flask-free."""
    py_files = sorted(_SYSTEM_DIR.rglob("*.py"))
    assert py_files, "Expected at least one Python file under app/system/"

    violations: list[str] = []
    for py_file in py_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        rel = py_file.relative_to(_REPO_ROOT)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(_FORBIDDEN_SYSTEM_IMPORT_PREFIXES):
                        violations.append(f"{rel}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.startswith(_FORBIDDEN_SYSTEM_IMPORT_PREFIXES):
                    violations.append(f"{rel}:{node.lineno} imports from {node.module}")

    assert not violations, "Forbidden imports in app/system/:\n" + "\n".join(violations)


@pytest.mark.unit
def test_templates_contain_no_sql():
    """Jinja2 templates must never embed raw SQL statements."""
    html_files = sorted(_TEMPLATES_DIR.rglob("*.html"))
    violations: list[str] = []
    for html_file in html_files:
        content = html_file.read_text(encoding="utf-8")
        if _TEMPLATE_SQL_RE.search(content):
            violations.append(str(html_file.relative_to(_REPO_ROOT)))

    assert not violations, f"SQL found in templates: {violations}"
