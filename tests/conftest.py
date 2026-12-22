"""Shared pytest fixtures for unit, System (DB rollback), and HTTP (TRUNCATE) tests.

Database safety policy:
  * Tests NEVER run against a non-test database: the target database name in
    ``TEST_DATABASE_URL`` (or derived from ``DATABASE_URL``) MUST contain
    ``"test"`` (case-insensitive), otherwise pytest refuses to touch it.
  * Schema setup (``db/sql/RESET.sql`` + ordered ``db/sql/NN-*.sql`` files)
    runs once per test session, and ONLY when a DB-backed test is collected
    and executed (pure unit tests run completely offline).
  * ``db_conn`` wraps each ``tests/system/`` test in an outer transaction and
    always rolls back on teardown (so inner ``with conn.transaction():`` calls
    run safely as SAVEPOINTs).
  * ``clean_db`` / ``client`` truncate all data tables (preserving the fixed
    ``roles`` lookup table) so Flask HTTP tests exercise real ``commit()`` and
    ``close_db()`` lifecycle behavior cleanly.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest
from dotenv import load_dotenv
from psycopg import sql
from psycopg.rows import dict_row

from app import create_app
from config import Config

load_dotenv()

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SQL_DIR = _REPO_ROOT / "db" / "sql"
_DROP_SQL_PATH = _SQL_DIR / "RESET.sql"
_SQL_FILE_RE = re.compile(r"^\d{2}-.+\.sql$")


def _collect_schema_sql_files() -> list[Path]:
    """Return ordered ``NN-*.sql`` schema files from ``db/sql/`` (matching ``dbtool.py``)."""
    return sorted(
        path
        for path in _SQL_DIR.iterdir()
        if path.is_file() and _SQL_FILE_RE.match(path.name)
    )


_DATA_TABLES_TO_TRUNCATE = (
    "tournament_status_history, placements, placement_tiers, result_reports, matches, "
    "registrations, tournaments, join_requests, team_memberships, teams, "
    "games, player_profiles, user_sessions, user_roles, users"
)


def _resolve_test_database_url() -> str:
    """Resolve and validate the dedicated test PostgreSQL URL."""
    explicit = os.environ.get("TEST_DATABASE_URL", "").strip()
    if explicit:
        url = explicit
    else:
        base_url = os.environ.get(
            "DATABASE_URL",
            "postgresql://postgres:postgres@localhost:5432/beestrike",
        ).strip()
        parts = urlsplit(base_url)
        db_name = parts.path.lstrip("/")
        if not db_name:
            raise pytest.UsageError(
                "Could not determine database name from DATABASE_URL. "
                "Set TEST_DATABASE_URL explicitly."
            )
        target_db = db_name if "test" in db_name.lower() else f"{db_name}_test"
        url = urlunsplit(parts._replace(path=f"/{target_db}"))

    db_name = urlsplit(url).path.lstrip("/")
    if "test" not in db_name.lower():
        raise pytest.UsageError(
            f"Refusing to run tests against non-test database '{db_name}'. "
            "TEST_DATABASE_URL must point to a database whose name contains 'test'."
        )
    return url


def _truncate_all_data_tables(conn: psycopg.Connection[Any]) -> None:
    """Clear all non-lookup tables while preserving the fixed ``roles`` table."""
    with conn.cursor() as cur:
        cur.execute(
            f"TRUNCATE TABLE {_DATA_TABLES_TO_TRUNCATE} RESTART IDENTITY CASCADE"
        )


@pytest.fixture(scope="session")
def test_database_url() -> str:
    return _resolve_test_database_url()


def _ensure_test_database_exists(test_database_url: str) -> None:
    """Create the validated *test* database via the 'postgres' maintenance DB if missing."""
    parts = urlsplit(test_database_url)
    db_name = parts.path.lstrip("/")
    admin_url = urlunsplit(parts._replace(path="/postgres"))
    try:
        with psycopg.connect(admin_url, autocommit=True) as admin_conn:
            with admin_conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM pg_database WHERE datname = %s",
                    (db_name,),
                )
                if cur.fetchone() is None:
                    cur.execute(
                        sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name))
                    )
    except psycopg.Error as exc:
        raise pytest.UsageError(
            f"Test database '{db_name}' does not exist and could not be created "
            f"automatically ({exc}). Create it manually with: createdb {db_name}"
        ) from exc


@pytest.fixture(scope="session")
def test_db_schema(test_database_url: str) -> str:
    """Reset and load the full BeeStrike schema once per test session."""
    db_name = urlsplit(test_database_url).path.lstrip("/")
    try:
        conn = psycopg.connect(test_database_url, autocommit=True)
    except psycopg.OperationalError as exc:
        if "does not exist" in str(exc).lower():
            _ensure_test_database_exists(test_database_url)
            conn = psycopg.connect(test_database_url, autocommit=True)
        else:
            raise pytest.UsageError(
                f"Could not connect to test database '{db_name}': {exc}"
            ) from exc

    try:
        conn.execute(_DROP_SQL_PATH.read_text(encoding="utf-8-sig"))
        for sql_file in _collect_schema_sql_files():
            conn.execute(sql_file.read_text(encoding="utf-8-sig"))
    finally:
        conn.close()

    return test_database_url


@pytest.fixture()
def db_conn(test_db_schema: str) -> Iterator[psycopg.Connection[Any]]:
    """Transaction-isolated connection for ``tests/system/`` tests.

    Starts an outer transaction immediately so that any ``with conn.transaction():``
    inside System functions executes as a nested SAVEPOINT and is guaranteed to
    roll back on teardown.
    """
    conn = psycopg.connect(test_db_schema, row_factory=dict_row)
    with conn.cursor() as cur:
        cur.execute("SELECT 1")
    try:
        yield conn
    finally:
        conn.rollback()
        conn.close()


@pytest.fixture()
def clean_db(test_db_schema: str) -> Iterator[psycopg.Connection[Any]]:
    """TRUNCATE-isolated autocommit connection for HTTP/Blueprint tests.

    Commits fixture inserts immediately so Flask requests on separate
    connections see them, and truncates all data tables before and after each
    test (preserving ``roles``).
    """
    conn = psycopg.connect(test_db_schema, row_factory=dict_row, autocommit=True)
    _truncate_all_data_tables(conn)
    try:
        yield conn
    finally:
        _truncate_all_data_tables(conn)
        conn.close()


@pytest.fixture()
def flask_app(clean_db: psycopg.Connection[Any], test_database_url: str):
    """Flask application configured against the isolated test database."""

    class _TestConfig(Config):
        TESTING = True
        DATABASE_URL = test_database_url
        SECRET_KEY = "beestrike-pytest-secret"

    return create_app(_TestConfig)


@pytest.fixture()
def client(flask_app):
    """Flask test client bound to ``flask_app``."""
    return flask_app.test_client()
