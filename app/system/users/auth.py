"""Account registration, login, and password change operations.

Owner:  Ömer Furkan Yürük
Tables: users, user_roles, roles, user_sessions
Spec:   docs/users.md (BS-003 to BS-005, BS-008, BS-012, BS-013, BS-017, BS-018,
                       FR-006, FR-007, FR-009)
"""

from __future__ import annotations

from typing import Any

import psycopg
from psycopg import errors as pg_errors
from werkzeug.security import check_password_hash, generate_password_hash

from app.system.core.errors import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)

from .sessions import generate_session_token, get_user_roles
from .types import MIN_PASSWORD_LENGTH, UserAccountRow


def register_user(
    conn: psycopg.Connection[Any],
    username: str,
    email: str,
    password: str,
) -> UserAccountRow:
    """Create a new user account and assign the default 'player' role in one transaction (FR-006).

    Enforces case-insensitive uniqueness on username and email through database
    unique indexes and hashes passwords with Werkzeug (salted hash, never plain text).
    """
    if (
        not isinstance(username, str)
        or not isinstance(email, str)
        or not isinstance(password, str)
    ):
        raise ValidationError("Username, email, and password must be strings.")
    clean_username = username.strip()
    clean_email = email.strip()

    if len(clean_username) < 3 or len(clean_username) > 30:
        raise ValidationError("Username must be between 3 and 30 characters.")
    if (
        len(clean_email) > 254
        or "@" not in clean_email
        or clean_email.startswith("@")
        or clean_email.endswith("@")
    ):
        raise ValidationError("Please provide a valid email address.")
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
        )

    password_hash = generate_password_hash(password)

    try:
        with conn.transaction(), conn.cursor() as cur:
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
            raise ConflictError("Username is already taken.") from exc
        if "email" in constraint:
            raise ConflictError("Email address is already registered.") from exc
        raise ConflictError("Username or email is already in use.") from exc
    except pg_errors.CheckViolation as exc:
        raise ValidationError("Invalid registration data.") from exc

    return {
        "user_id": user["user_id"],
        "username": user["username"],
        "email": user["email"],
        "is_active": user["is_active"],
        "created_at": user["created_at"],
        "deactivated_at": user["deactivated_at"],
        "roles": ["player"],
    }


def login_user(
    conn: psycopg.Connection[Any],
    username: str,
    password: str,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict[str, Any]:
    """Verify credentials for an active user and open a new login session (FR-007).

    Returns the opaque session token (to be sent to the client), session metadata,
    and the authenticated user summary (without password_hash).
    """
    if not isinstance(username, str) or not isinstance(password, str):
        raise AuthenticationError("Username and password are required.")
    identifier = username.strip()
    if not identifier or not password:
        raise AuthenticationError("Username and password are required.")

    with conn.cursor() as cur:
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

    raw_token, token_hash = generate_session_token()
    trimmed_ua = user_agent[:255] if user_agent else None

    with conn.transaction(), conn.cursor() as cur:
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

    roles = get_user_roles(conn, user["user_id"])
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


def change_password(
    conn: psycopg.Connection[Any],
    user_id: int,
    current_password: str,
    new_password: str,
) -> int:
    """Verify current password, store new hash, and terminate all open sessions (FR-009, BS-013).

    Runs atomically in a single transaction so that once the password changes,
    every open session of the user is closed with ``end_reason = 'password_changed'``
    and the user must sign in again with the new password.

    Returns the number of sessions closed.
    """
    if (
        not isinstance(current_password, str)
        or not isinstance(new_password, str)
        or not current_password
        or not new_password
    ):
        raise ValidationError("Current password and new password are required.")
    if len(new_password) < MIN_PASSWORD_LENGTH:
        raise ValidationError(
            f"New password must be at least {MIN_PASSWORD_LENGTH} characters long."
        )
    if current_password == new_password:
        raise ValidationError("New password must differ from the current password.")

    with conn.transaction(), conn.cursor() as cur:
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

        # FR-009 / BS-013: terminate all open sessions on password change
        cur.execute(
            """
            UPDATE user_sessions
            SET ended_at = GREATEST(now(), created_at),
                end_reason = 'password_changed'
            WHERE user_id = %s
              AND ended_at IS NULL
            """,
            (user_id,),
        )
        return cur.rowcount
