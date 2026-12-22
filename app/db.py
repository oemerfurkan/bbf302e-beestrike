"""Database access with raw SQL through psycopg 3. No ORM is used.

Rules for every query in this project (NFR-05):
  * always pass values as parameters:  query_all("SELECT ... WHERE x = %s", (x,))
  * never build SQL with f-strings or string concatenation of user input
"""

import psycopg
from flask import current_app, g
from psycopg.rows import dict_row


def get_db():
    """Return the connection of the current request, opening it on first use."""
    if "db" not in g:
        g.db = psycopg.connect(
            current_app.config["DATABASE_URL"],
            row_factory=dict_row,
            options="-c timezone=UTC",
        )  # type: ignore
    return g.db


def close_db(exc=None):
    """Commit if the request succeeded, roll back if it failed, then close."""
    conn = g.pop("db", None)
    if conn is None:
        return
    if exc is None:
        conn.commit()
    else:
        conn.rollback()
    conn.close()


def query_all(sql, params=()):
    with get_db().cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def query_one(sql, params=()):
    with get_db().cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def execute(sql, params=()):
    """Run INSERT / UPDATE / DELETE. Returns the number of affected rows."""
    with get_db().cursor() as cur:
        cur.execute(sql, params)
        return cur.rowcount


def init_app(app):
    app.teardown_appcontext(close_db)
