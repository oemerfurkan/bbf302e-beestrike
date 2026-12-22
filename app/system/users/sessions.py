"""Session lifecycle, token hashing, and role lookup queries.

Owner:  Ömer Furkan Yürük
Tables: user_sessions, users, user_roles, roles
Spec:   docs/users.md (BS-008, BS-012 to BS-015, FR-003 to FR-005, FR-008)
"""

from __future__ import annotations

import hashlib
import secrets
from typing import Any

import psycopg

from .types import DEFAULT_SESSION_TIMEOUT_MINUTES, SessionRow


def hash_session_token(raw_token: str) -> str:
    """Return the 64-character SHA-256 hex digest stored in user_sessions.token_hash."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_session_token() -> tuple[str, str]:
    """Generate a high-entropy opaque session token and its SHA-256 hex hash."""
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_session_token(raw_token)


def get_user_roles(
    conn: psycopg.Connection[Any],
    user_id: int,
) -> list[str]:
    """Return the ordered list of role names held by a user."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT r.role_name
            FROM user_roles ur
            JOIN roles r ON r.role_id = ur.role_id
            WHERE ur.user_id = %s
            ORDER BY r.role_id ASC
            """,
            (user_id,),
        )
        return [row["role_name"] for row in cur.fetchall()]


def validate_and_touch_session(
    conn: psycopg.Connection[Any],
    raw_token: str,
    timeout_minutes: int = DEFAULT_SESSION_TIMEOUT_MINUTES,
) -> dict[str, Any] | None:
    """Validate an active session token and update last_seen_at (FR-003, FR-004).

    If the session is inactive beyond ``timeout_minutes`` (BS-014: 30 minutes),
    marks it ended with ``end_reason = 'expired'`` and returns ``None``.
    If the account is deactivated, marks the session ``'deactivated'`` and returns ``None``.
    """
    if not raw_token:
        return None

    token_hash = hash_session_token(raw_token)

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT s.session_id,
                   s.user_id,
                   s.created_at,
                   s.last_seen_at,
                   s.ended_at,
                   s.end_reason,
                   s.ip_address::text AS ip_address,
                   s.user_agent,
                   (s.last_seen_at < now() - make_interval(mins => %s)) AS is_expired,
                   u.username,
                   u.email,
                   u.is_active
            FROM user_sessions s
            JOIN users u ON u.user_id = s.user_id
            WHERE s.token_hash = %s
            FOR UPDATE OF s
            """,
            (timeout_minutes, token_hash),
        )
        row = cur.fetchone()
        if row is None or row["ended_at"] is not None:
            return None

        if not row["is_active"]:
            cur.execute(
                """
                UPDATE user_sessions
                SET ended_at = GREATEST(now(), created_at),
                    end_reason = 'deactivated'
                WHERE session_id = %s AND ended_at IS NULL
                """,
                (row["session_id"],),
            )
            return None

        if row["is_expired"]:
            cur.execute(
                """
                UPDATE user_sessions
                SET ended_at = GREATEST(now(), created_at),
                    end_reason = 'expired'
                WHERE session_id = %s AND ended_at IS NULL
                """,
                (row["session_id"],),
            )
            return None

        cur.execute(
            """
            UPDATE user_sessions
            SET last_seen_at = now()
            WHERE session_id = %s AND ended_at IS NULL
            RETURNING last_seen_at
            """,
            (row["session_id"],),
        )
        updated = cur.fetchone()

    roles = get_user_roles(conn, row["user_id"])
    return {
        "session_id": row["session_id"],
        "user_id": row["user_id"],
        "username": row["username"],
        "email": row["email"],
        "is_active": row["is_active"],
        "roles": roles,
        "last_seen_at": updated["last_seen_at"] if updated else row["last_seen_at"],
    }


def logout_session(
    conn: psycopg.Connection[Any],
    raw_token: str,
) -> bool:
    """End an open session by its raw token with end_reason = 'logout' (FR-008)."""
    if not raw_token:
        return False

    token_hash = hash_session_token(raw_token)
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            UPDATE user_sessions
            SET ended_at = GREATEST(now(), created_at),
                end_reason = 'logout'
            WHERE token_hash = %s
              AND ended_at IS NULL
            RETURNING session_id
            """,
            (token_hash,),
        )
        return cur.fetchone() is not None


def expire_stale_sessions(
    conn: psycopg.Connection[Any],
    timeout_minutes: int = DEFAULT_SESSION_TIMEOUT_MINUTES,
    user_id: int | None = None,
) -> int:
    """Close open sessions whose last_seen_at exceeds timeout_minutes (FR-004)."""
    with conn.transaction(), conn.cursor() as cur:
        if user_id is None:
            cur.execute(
                """
                UPDATE user_sessions
                SET ended_at = GREATEST(now(), created_at),
                    end_reason = 'expired'
                WHERE ended_at IS NULL
                  AND last_seen_at < now() - make_interval(mins => %s)
                """,
                (timeout_minutes,),
            )
        else:
            cur.execute(
                """
                UPDATE user_sessions
                SET ended_at = GREATEST(now(), created_at),
                    end_reason = 'expired'
                WHERE user_id = %s
                  AND ended_at IS NULL
                  AND last_seen_at < now() - make_interval(mins => %s)
                """,
                (user_id, timeout_minutes),
            )
        return cur.rowcount


def list_user_active_sessions(
    conn: psycopg.Connection[Any],
    user_id: int,
    timeout_minutes: int = DEFAULT_SESSION_TIMEOUT_MINUTES,
) -> list[SessionRow]:
    """List a user's currently active sessions (FR-005, BS-014)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT session_id,
                   user_id,
                   created_at,
                   last_seen_at,
                   ended_at,
                   end_reason,
                   ip_address::text AS ip_address,
                   user_agent
            FROM user_sessions
            WHERE user_id = %s
              AND ended_at IS NULL
              AND last_seen_at >= now() - make_interval(mins => %s)
            ORDER BY last_seen_at DESC, session_id DESC
            """,
            (user_id, timeout_minutes),
        )
        return cur.fetchall()


def close_user_session(
    conn: psycopg.Connection[Any],
    user_id: int,
    session_id: int,
    timeout_minutes: int = DEFAULT_SESSION_TIMEOUT_MINUTES,
) -> bool:
    """Close a specific active session belonging to user_id with end_reason = 'logout' (FR-005).

    If the target session is open in the database but already past ``timeout_minutes``
    (BS-014), closes it with ``end_reason = 'expired'`` (FR-004) and returns ``False``
    so callers treat it as no longer active.
    """
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT session_id,
                   ended_at,
                   (last_seen_at < now() - make_interval(mins => %s)) AS is_expired
            FROM user_sessions
            WHERE session_id = %s
              AND user_id = %s
            FOR UPDATE
            """,
            (timeout_minutes, session_id, user_id),
        )
        row = cur.fetchone()
        if row is None or row["ended_at"] is not None:
            return False

        if row["is_expired"]:
            cur.execute(
                """
                UPDATE user_sessions
                SET ended_at = GREATEST(now(), created_at),
                    end_reason = 'expired'
                WHERE session_id = %s
                  AND ended_at IS NULL
                """,
                (session_id,),
            )
            return False

        cur.execute(
            """
            UPDATE user_sessions
            SET ended_at = GREATEST(now(), created_at),
                end_reason = 'logout'
            WHERE session_id = %s
              AND user_id = %s
              AND ended_at IS NULL
            RETURNING session_id
            """,
            (session_id, user_id),
        )
        return cur.fetchone() is not None
