"""Raw SQL queries for users, roles, sessions, and player profiles.

Owner:  Ömer Furkan Yürük
Tables: users, roles, user_roles, user_sessions, player_profiles
Requirements: FR-01 to FR-07, NFR-01 to NFR-03
Complex Queries: Q-01, Q-02, Q-03

All queries are raw, parameterized SQL through psycopg 3 (no ORM).
Functions accept an optional ``conn`` argument so they can be called either
inside a Flask request (defaulting to ``app.db.get_db()``) or from a
standalone script / test.
"""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import date, datetime
from typing import Any, TypedDict

import psycopg
from psycopg import errors as pg_errors
from werkzeug.security import check_password_hash, generate_password_hash

from app.db import get_db

DEFAULT_SESSION_TIMEOUT_MINUTES = 30
MIN_PASSWORD_LENGTH = 8
_COUNTRY_CODE_RE = re.compile(r"^[A-Z]{2}$")


class UserError(ValueError):
    """Base domain error for user and authentication operations."""


class DuplicateValueError(UserError):
    """Raised when a unique constraint (username, email, gamertag) is violated."""


class AuthenticationError(UserError):
    """Raised when credentials or session validation fail."""


class AuthorizationError(UserError):
    """Raised when the caller lacks required permissions."""


class NotFoundError(UserError):
    """Raised when a target user, profile, session, or tournament is not found."""


class BusinessRuleError(UserError):
    """Raised when a business invariant (e.g. last admin, unfinished tournament) blocks an action."""


class UserAccountRow(TypedDict):
    user_id: int
    username: str
    email: str
    is_active: bool
    created_at: datetime
    deactivated_at: datetime | None
    roles: list[str]


class SessionRow(TypedDict):
    session_id: int
    user_id: int
    created_at: datetime
    last_seen_at: datetime
    ended_at: datetime | None
    end_reason: str | None
    ip_address: str | None
    user_agent: str | None


class PlayerProfileRow(TypedDict):
    user_id: int
    username: str
    gamertag: str
    country_code: str | None
    birth_date: date | None
    bio: str | None
    updated_at: datetime


def _resolve_conn(conn: psycopg.Connection[Any] | None) -> psycopg.Connection[Any]:
    return conn if conn is not None else get_db()


def hash_session_token(raw_token: str) -> str:
    """Return the 64-character SHA-256 hex digest stored in user_sessions.token_hash."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _generate_session_token() -> tuple[str, str]:
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_session_token(raw_token)


def get_user_roles(
    user_id: int,
    conn: psycopg.Connection[Any] | None = None,
) -> list[str]:
    """Return the ordered list of role names held by a user."""
    db_conn = _resolve_conn(conn)
    with db_conn.cursor() as cur:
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


# ---------------------------------------------------------------------------
# FR-01: Register an account (C)
# ---------------------------------------------------------------------------


def register_user(
    username: str,
    email: str,
    password: str,
    conn: psycopg.Connection[Any] | None = None,
) -> UserAccountRow:
    """Create a new user account and assign the default 'player' role in one transaction.

    Enforces case-insensitive uniqueness on username and email through the database
    unique indexes and hashes passwords with Werkzeug (salted hash, never plain text).
    """
    clean_username = (username or "").strip()
    clean_email = (email or "").strip()

    if len(clean_username) < 3 or len(clean_username) > 30:
        raise UserError("Username must be between 3 and 30 characters.")
    if len(clean_email) > 254 or "@" not in clean_email or clean_email.startswith("@") or clean_email.endswith("@"):
        raise UserError("Please provide a valid email address.")
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        raise UserError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")

    password_hash = generate_password_hash(password)
    db_conn = _resolve_conn(conn)

    try:
        with db_conn.transaction(), db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO users (username, email, password_hash)
                VALUES (%s, %s, %s)
                RETURNING user_id, username, email, is_active, created_at, deactivated_at
                """,
                (clean_username, clean_email, password_hash),
            )
            user = cur.fetchone()

            cur.execute(
                """
                INSERT INTO user_roles (user_id, role_id, granted_by)
                SELECT %s, role_id, NULL
                FROM roles
                WHERE role_name = 'player'
                """,
                (user["user_id"],),
            )
    except pg_errors.UniqueViolation as exc:
        constraint = exc.diag.constraint_name or ""
        if "username" in constraint:
            raise DuplicateValueError("Username is already taken.") from exc
        if "email" in constraint:
            raise DuplicateValueError("Email address is already registered.") from exc
        raise DuplicateValueError("Username or email is already in use.") from exc
    except pg_errors.CheckViolation as exc:
        raise UserError("Invalid registration data.") from exc

    return {
        "user_id": user["user_id"],
        "username": user["username"],
        "email": user["email"],
        "is_active": user["is_active"],
        "created_at": user["created_at"],
        "deactivated_at": user["deactivated_at"],
        "roles": ["player"],
    }


# ---------------------------------------------------------------------------
# FR-02: Log in, validate/touch session (30-min timeout NFR-02), and log out
# ---------------------------------------------------------------------------


def login_user(
    username: str,
    password: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
    conn: psycopg.Connection[Any] | None = None,
) -> dict[str, Any]:
    """Verify credentials for an active user and open a new login session.

    Returns the opaque session token (to be sent to the client), session metadata,
    and the authenticated user summary (without password_hash).
    """
    identifier = (username or "").strip()
    if not identifier or not password:
        raise AuthenticationError("Username and password are required.")

    db_conn = _resolve_conn(conn)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT user_id, username, email, password_hash, is_active,
                   created_at, deactivated_at
            FROM users
            WHERE LOWER(username) = LOWER(%s)
               OR LOWER(email) = LOWER(%s)
            LIMIT 1
            """,
            (identifier, identifier),
        )
        user = cur.fetchone()

    if user is None or not check_password_hash(user["password_hash"], password):
        raise AuthenticationError("Invalid username or password.")
    if not user["is_active"]:
        raise AuthenticationError("This account has been deactivated.")

    raw_token, token_hash = _generate_session_token()
    trimmed_ua = user_agent[:255] if user_agent else None

    with db_conn.transaction(), db_conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO user_sessions (user_id, token_hash, ip_address, user_agent)
            VALUES (%s, %s, %s, %s)
            RETURNING session_id, user_id, created_at, last_seen_at,
                      ended_at, end_reason, ip_address::text AS ip_address, user_agent
            """,
            (user["user_id"], token_hash, ip_address, trimmed_ua),
        )
        session = cur.fetchone()

    roles = get_user_roles(user["user_id"], conn=db_conn)
    return {
        "token": raw_token,
        "session": dict(session),
        "user": {
            "user_id": user["user_id"],
            "username": user["username"],
            "email": user["email"],
            "is_active": user["is_active"],
            "created_at": user["created_at"],
            "deactivated_at": user["deactivated_at"],
            "roles": roles,
        },
    }


def validate_and_touch_session(
    raw_token: str,
    timeout_minutes: int = DEFAULT_SESSION_TIMEOUT_MINUTES,
    conn: psycopg.Connection[Any] | None = None,
) -> dict[str, Any] | None:
    """Validate an active session token and update last_seen_at.

    If the session is inactive beyond ``timeout_minutes`` (NFR-02: 30 minutes),
    marks it ended with ``end_reason = 'expired'`` and returns ``None``.
    If the account is deactivated, marks the session ``'deactivated'`` and returns ``None``.
    """
    if not raw_token:
        return None

    token_hash = hash_session_token(raw_token)
    db_conn = _resolve_conn(conn)

    with db_conn.transaction(), db_conn.cursor() as cur:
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
                SET ended_at = now(), end_reason = 'deactivated'
                WHERE session_id = %s AND ended_at IS NULL
                """,
                (row["session_id"],),
            )
            return None

        if row["is_expired"]:
            cur.execute(
                """
                UPDATE user_sessions
                SET ended_at = now(), end_reason = 'expired'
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

    roles = get_user_roles(row["user_id"], conn=db_conn)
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
    raw_token: str,
    conn: psycopg.Connection[Any] | None = None,
) -> bool:
    """End an open session by its raw token with end_reason = 'logout'."""
    if not raw_token:
        return False

    token_hash = hash_session_token(raw_token)
    db_conn = _resolve_conn(conn)
    with db_conn.transaction(), db_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE user_sessions
            SET ended_at = now(), end_reason = 'logout'
            WHERE token_hash = %s
              AND ended_at IS NULL
            RETURNING session_id
            """,
            (token_hash,),
        )
        return cur.fetchone() is not None


def expire_stale_sessions(
    timeout_minutes: int = DEFAULT_SESSION_TIMEOUT_MINUTES,
    user_id: int | None = None,
    conn: psycopg.Connection[Any] | None = None,
) -> int:
    """Close open sessions whose last_seen_at exceeds timeout_minutes."""
    db_conn = _resolve_conn(conn)
    with db_conn.transaction(), db_conn.cursor() as cur:
        if user_id is None:
            cur.execute(
                """
                UPDATE user_sessions
                SET ended_at = now(), end_reason = 'expired'
                WHERE ended_at IS NULL
                  AND last_seen_at < now() - make_interval(mins => %s)
                """,
                (timeout_minutes,),
            )
        else:
            cur.execute(
                """
                UPDATE user_sessions
                SET ended_at = now(), end_reason = 'expired'
                WHERE user_id = %s
                  AND ended_at IS NULL
                  AND last_seen_at < now() - make_interval(mins => %s)
                """,
                (user_id, timeout_minutes),
            )
        return cur.rowcount


# ---------------------------------------------------------------------------
# FR-03: Create or edit player profile (C, R, U)
# ---------------------------------------------------------------------------


def get_player_profile(
    user_id: int,
    conn: psycopg.Connection[Any] | None = None,
) -> PlayerProfileRow | None:
    """Return a user's public player profile, or None if no profile exists yet."""
    db_conn = _resolve_conn(conn)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT pp.user_id,
                   u.username,
                   pp.gamertag,
                   pp.country_code,
                   pp.birth_date,
                   pp.bio,
                   pp.updated_at
            FROM player_profiles pp
            JOIN users u ON u.user_id = pp.user_id
            WHERE pp.user_id = %s
            """,
            (user_id,),
        )
        return cur.fetchone()


def upsert_player_profile(
    user_id: int,
    gamertag: str,
    country_code: str | None = None,
    birth_date: date | str | None = None,
    bio: str | None = None,
    conn: psycopg.Connection[Any] | None = None,
) -> PlayerProfileRow:
    """Create or update a player's public profile using INSERT ... ON CONFLICT DO UPDATE."""
    clean_gamertag = (gamertag or "").strip()
    if not clean_gamertag or len(clean_gamertag) > 30:
        raise UserError("Gamertag is required and must be at most 30 characters.")

    clean_country: str | None = None
    if country_code is not None and str(country_code).strip() != "":
        clean_country = str(country_code).strip().upper()
        if not _COUNTRY_CODE_RE.match(clean_country):
            raise UserError("Country code must be a 2-letter ISO 3166-1 alpha-2 code (e.g. TR, US).")

    clean_birth_date: date | None = None
    if birth_date is not None and birth_date != "":
        if isinstance(birth_date, str):
            try:
                clean_birth_date = date.fromisoformat(birth_date)
            except ValueError as exc:
                raise UserError("Birth date must be in YYYY-MM-DD format.") from exc
        else:
            clean_birth_date = birth_date
        if clean_birth_date >= date.today():
            raise UserError("Birth date must be in the past.")

    clean_bio = bio.strip() if isinstance(bio, str) else None
    if clean_bio is not None and len(clean_bio) > 500:
        raise UserError("Bio must be at most 500 characters.")

    db_conn = _resolve_conn(conn)
    try:
        with db_conn.transaction(), db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO player_profiles
                    (user_id, gamertag, country_code, birth_date, bio, updated_at)
                VALUES (%s, %s, %s, %s, %s, now())
                ON CONFLICT (user_id) DO UPDATE
                SET gamertag     = EXCLUDED.gamertag,
                    country_code = EXCLUDED.country_code,
                    birth_date   = EXCLUDED.birth_date,
                    bio          = EXCLUDED.bio,
                    updated_at   = now()
                RETURNING user_id, gamertag, country_code, birth_date, bio, updated_at
                """,
                (user_id, clean_gamertag, clean_country, clean_birth_date, clean_bio),
            )
            profile = cur.fetchone()
            cur.execute("SELECT username FROM users WHERE user_id = %s", (user_id,))
            user = cur.fetchone()
    except pg_errors.UniqueViolation as exc:
        raise DuplicateValueError("Gamertag is already taken.") from exc
    except pg_errors.ForeignKeyViolation as exc:
        raise NotFoundError(f"User {user_id} does not exist.") from exc
    except pg_errors.CheckViolation as exc:
        raise UserError("Profile fields violated a validation constraint.") from exc

    return {
        "user_id": profile["user_id"],
        "username": user["username"],
        "gamertag": profile["gamertag"],
        "country_code": profile["country_code"],
        "birth_date": profile["birth_date"],
        "bio": profile["bio"],
        "updated_at": profile["updated_at"],
    }


# ---------------------------------------------------------------------------
# FR-06: Change password and list / close own active sessions (R, U)
# ---------------------------------------------------------------------------


def change_password(
    user_id: int,
    current_password: str,
    new_password: str,
    conn: psycopg.Connection[Any] | None = None,
) -> None:
    """Verify the user's current password and store the new Werkzeug hash."""
    if not current_password or not new_password:
        raise UserError("Current password and new password are required.")
    if len(new_password) < MIN_PASSWORD_LENGTH:
        raise UserError(f"New password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if current_password == new_password:
        raise UserError("New password must differ from the current password.")

    db_conn = _resolve_conn(conn)
    with db_conn.transaction(), db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT user_id, password_hash, is_active
            FROM users
            WHERE user_id = %s
            FOR UPDATE
            """,
            (user_id,),
        )
        user = cur.fetchone()
        if user is None:
            raise NotFoundError(f"User {user_id} does not exist.")
        if not user["is_active"]:
            raise AuthenticationError("Deactivated accounts cannot change password.")
        if not check_password_hash(user["password_hash"], current_password):
            raise AuthenticationError("Current password is incorrect.")

        new_hash = generate_password_hash(new_password)
        cur.execute(
            """
            UPDATE users
            SET password_hash = %s
            WHERE user_id = %s
            """,
            (new_hash, user_id),
        )


def list_user_active_sessions(
    user_id: int,
    timeout_minutes: int = DEFAULT_SESSION_TIMEOUT_MINUTES,
    conn: psycopg.Connection[Any] | None = None,
) -> list[SessionRow]:
    """List a user's currently active sessions (open and seen within timeout_minutes)."""
    db_conn = _resolve_conn(conn)
    with db_conn.cursor() as cur:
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
    user_id: int,
    session_id: int,
    conn: psycopg.Connection[Any] | None = None,
) -> bool:
    """Close a specific open session belonging to user_id with end_reason = 'logout'."""
    db_conn = _resolve_conn(conn)
    with db_conn.transaction(), db_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE user_sessions
            SET ended_at = now(), end_reason = 'logout'
            WHERE session_id = %s
              AND user_id = %s
              AND ended_at IS NULL
            RETURNING session_id
            """,
            (session_id, user_id),
        )
        return cur.fetchone() is not None
