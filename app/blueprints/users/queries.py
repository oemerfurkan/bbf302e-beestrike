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


class AdminUserListRow(TypedDict):
    user_id: int
    username: str
    email: str
    is_active: bool
    created_at: datetime
    deactivated_at: datetime | None
    roles: str
    active_session_count: int
    active_team_count: int


class BlockedOrganizerRow(TypedDict):
    user_id: int
    username: str
    email: str
    is_active: bool
    unfinished_tournaments: int
    active_admin_count: int


class PlayerActivityRow(TypedDict):
    activity_type: str
    activity_at: datetime
    game_name: str
    team_id: int
    team_name: str
    team_tag: str
    tournament_id: int | None
    tournament_name: str | None
    match_id: int | None
    status: str
    details: str | None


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


# ---------------------------------------------------------------------------
# Complex Query Q-01 (FR-04): Admin user list with roles, sessions, team count
# ---------------------------------------------------------------------------


def list_users_for_admin(
    search: str | None = None,
    is_active: bool | None = None,
    timeout_minutes: int = DEFAULT_SESSION_TIMEOUT_MINUTES,
    conn: psycopg.Connection[Any] | None = None,
) -> list[AdminUserListRow]:
    """Return one row per user with roles, active session count, and active team count (Q-01).

    Uses LEFT JOINs across users, user_roles, roles, user_sessions and team_memberships,
    STRING_AGG for roles, COUNT ... FILTER for active sessions and active teams,
    GROUP BY, optional ILIKE search on username/email, and optional status filter.
    """
    conditions: list[str] = []
    params: list[Any] = [timeout_minutes]

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        conditions.append("(u.username ILIKE %s OR u.email ILIKE %s)")
        params.extend([pattern, pattern])

    if is_active is not None:
        conditions.append("u.is_active = %s")
        params.append(is_active)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    sql = f"""
        SELECT u.user_id,
               u.username,
               u.email,
               u.is_active,
               u.created_at,
               u.deactivated_at,
               COALESCE(
                   STRING_AGG(DISTINCT r.role_name, ', ' ORDER BY r.role_name),
                   ''
               ) AS roles,
               COUNT(DISTINCT s.session_id) FILTER (
                   WHERE s.ended_at IS NULL
                     AND s.last_seen_at >= now() - make_interval(mins => %s)
               ) AS active_session_count,
               COUNT(DISTINCT tm.team_id) FILTER (
                   WHERE tm.left_at IS NULL
               ) AS active_team_count
        FROM users u
        LEFT JOIN user_roles ur ON ur.user_id = u.user_id
        LEFT JOIN roles r ON r.role_id = ur.role_id
        LEFT JOIN user_sessions s ON s.user_id = u.user_id
        LEFT JOIN team_memberships tm ON tm.user_id = u.user_id
        {where_clause}
        GROUP BY u.user_id, u.username, u.email, u.is_active,
                 u.created_at, u.deactivated_at
        ORDER BY u.created_at DESC, u.user_id ASC
    """

    db_conn = _resolve_conn(conn)
    with db_conn.cursor() as cur:
        cur.execute(sql, tuple(params))
        return cur.fetchall()


# ---------------------------------------------------------------------------
# Complex Query Q-02 (FR-04, FR-05): Blocked organizers + active admin count
# ---------------------------------------------------------------------------


def list_blocked_organizers(
    conn: psycopg.Connection[Any] | None = None,
) -> list[BlockedOrganizerRow]:
    """Return organizers with unfinished tournaments who cannot be deactivated or demoted (Q-02).

    Includes a scalar subquery reporting the total number of active admins so callers
    can enforce both the unfinished-tournament guard and the last-active-admin guard.
    """
    db_conn = _resolve_conn(conn)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT u.user_id,
                   u.username,
                   u.email,
                   u.is_active,
                   COUNT(t.tournament_id) AS unfinished_tournaments,
                   (
                       SELECT COUNT(*)
                       FROM users u_adm
                       JOIN user_roles ur_adm ON ur_adm.user_id = u_adm.user_id
                       JOIN roles r_adm ON r_adm.role_id = ur_adm.role_id
                       WHERE u_adm.is_active = TRUE
                         AND r_adm.role_name = 'admin'
                   ) AS active_admin_count
            FROM users u
            JOIN user_roles ur ON ur.user_id = u.user_id
            JOIN roles r ON r.role_id = ur.role_id AND r.role_name = 'organizer'
            JOIN tournaments t
              ON t.organizer_id = u.user_id
             AND t.status NOT IN ('finished', 'cancelled')
            GROUP BY u.user_id, u.username, u.email, u.is_active
            HAVING COUNT(t.tournament_id) > 0
            ORDER BY unfinished_tournaments DESC, u.username ASC
            """
        )
        return cur.fetchall()


# ---------------------------------------------------------------------------
# Complex Query Q-03 (FR-07): A player's own activity feed (R)
# ---------------------------------------------------------------------------


def get_player_activity(
    user_id: int,
    conn: psycopg.Connection[Any] | None = None,
) -> list[PlayerActivityRow]:
    """Return a player's unified activity timeline: teams, registrations, and matches (Q-03).

    Combines the three activity types via UNION ALL, enforcing the roster date-range
    condition (event time between joined_at and left_at), ordered newest first.
    """
    db_conn = _resolve_conn(conn)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT 'team_membership' AS activity_type,
                   tm.joined_at AS activity_at,
                   g.name AS game_name,
                   t.team_id,
                   t.name AS team_name,
                   t.tag AS team_tag,
                   NULL::INTEGER AS tournament_id,
                   NULL::VARCHAR(120) AS tournament_name,
                   NULL::INTEGER AS match_id,
                   CASE
                       WHEN tm.left_at IS NULL THEN 'active'
                       ELSE COALESCE(tm.leave_reason, 'left')
                   END AS status,
                   CASE
                       WHEN t.captain_id = tm.user_id AND tm.left_at IS NULL THEN 'captain'
                       ELSE 'member'
                   END AS details
            FROM team_memberships tm
            JOIN teams t ON t.team_id = tm.team_id
            JOIN games g ON g.game_id = t.game_id
            WHERE tm.user_id = %s

            UNION ALL

            SELECT 'registration' AS activity_type,
                   reg.registered_at AS activity_at,
                   g.name AS game_name,
                   t.team_id,
                   t.name AS team_name,
                   t.tag AS team_tag,
                   tr.tournament_id,
                   tr.name AS tournament_name,
                   NULL::INTEGER AS match_id,
                   reg.status AS status,
                   CASE
                       WHEN reg.seed IS NOT NULL THEN 'seed #' || reg.seed::TEXT
                       ELSE NULL
                   END AS details
            FROM team_memberships tm
            JOIN teams t ON t.team_id = tm.team_id
            JOIN games g ON g.game_id = t.game_id
            JOIN registrations reg ON reg.team_id = t.team_id
            JOIN tournaments tr ON tr.tournament_id = reg.tournament_id
            WHERE tm.user_id = %s
              AND reg.registered_at >= tm.joined_at
              AND (tm.left_at IS NULL OR reg.registered_at <= tm.left_at)

            UNION ALL

            SELECT 'match' AS activity_type,
                   COALESCE(m.completed_at, m.scheduled_at, tr.start_date::TIMESTAMPTZ) AS activity_at,
                   g.name AS game_name,
                   t.team_id,
                   t.name AS team_name,
                   t.tag AS team_tag,
                   tr.tournament_id,
                   tr.name AS tournament_name,
                   m.match_id,
                   m.status AS status,
                   CASE
                       WHEN m.status = 'completed' AND m.winner_team_id = tm.team_id THEN 'won'
                       WHEN m.status = 'completed' THEN 'lost'
                       ELSE m.status
                   END AS details
            FROM team_memberships tm
            JOIN teams t ON t.team_id = tm.team_id
            JOIN games g ON g.game_id = t.game_id
            JOIN matches m ON tm.team_id IN (m.team1_id, m.team2_id)
            JOIN tournaments tr ON tr.tournament_id = m.tournament_id
            WHERE tm.user_id = %s
              AND m.status <> 'bye'
              AND COALESCE(m.completed_at, m.scheduled_at, tr.start_date::TIMESTAMPTZ) >= tm.joined_at
              AND (
                  tm.left_at IS NULL
                  OR COALESCE(m.completed_at, m.scheduled_at, tr.start_date::TIMESTAMPTZ) <= tm.left_at
              )

            ORDER BY activity_at DESC, activity_type ASC
            """,
            (user_id, user_id, user_id),
        )
        return cur.fetchall()


# ---------------------------------------------------------------------------
# FR-04: Activate and deactivate user accounts (U)
# ---------------------------------------------------------------------------


def activate_user(
    target_user_id: int,
    conn: psycopg.Connection[Any] | None = None,
) -> UserAccountRow:
    """Re-activate a previously deactivated user account."""
    db_conn = _resolve_conn(conn)
    with db_conn.transaction(), db_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE users
            SET is_active = TRUE,
                deactivated_at = NULL
            WHERE user_id = %s
            RETURNING user_id, username, email, is_active, created_at, deactivated_at
            """,
            (target_user_id,),
        )
        user = cur.fetchone()
        if user is None:
            raise NotFoundError(f"User {target_user_id} does not exist.")

    roles = get_user_roles(target_user_id, conn=db_conn)
    return {
        "user_id": user["user_id"],
        "username": user["username"],
        "email": user["email"],
        "is_active": user["is_active"],
        "created_at": user["created_at"],
        "deactivated_at": user["deactivated_at"],
        "roles": roles,
    }


def deactivate_user(
    target_user_id: int,
    conn: psycopg.Connection[Any] | None = None,
) -> dict[str, Any]:
    """Deactivate a user account in a single transaction (FR-04).

    Checks:
      1. User exists and is currently active.
      2. User does not organize any unfinished tournament (status NOT IN finished/cancelled).
      3. User is not the last active admin.

    Effects (atomic):
      * Sets users.is_active = FALSE, deactivated_at = now().
      * Ends all open sessions with end_reason = 'deactivated'.
      * For each active team captained by the user: transfers captaincy to the
        longest-standing active member, or disbands the team and withdraws its
        pending/approved registrations in unfinished tournaments.
      * Closes all remaining active team memberships of the user.
    """
    db_conn = _resolve_conn(conn)
    teams_transferred: list[dict[str, int]] = []
    teams_disbanded: list[int] = []
    registrations_withdrawn = 0

    with db_conn.transaction(), db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT user_id, username, email, is_active
            FROM users
            WHERE user_id = %s
            FOR UPDATE
            """,
            (target_user_id,),
        )
        user = cur.fetchone()
        if user is None:
            raise NotFoundError(f"User {target_user_id} does not exist.")
        if not user["is_active"]:
            raise BusinessRuleError("User is already deactivated.")

        # Guard 1: unfinished tournaments organized by this user
        cur.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM tournaments
            WHERE organizer_id = %s
              AND status NOT IN ('finished', 'cancelled')
            """,
            (target_user_id,),
        )
        if cur.fetchone()["cnt"] > 0:
            raise BusinessRuleError(
                "Cannot deactivate an organizer with unfinished tournaments. "
                "Reassign their tournaments first."
            )

        # Guard 2: cannot deactivate the last active admin
        cur.execute(
            """
            SELECT 1
            FROM user_roles ur
            JOIN roles r ON r.role_id = ur.role_id
            WHERE ur.user_id = %s AND r.role_name = 'admin'
            """,
            (target_user_id,),
        )
        if cur.fetchone() is not None:
            cur.execute(
                """
                SELECT u.user_id
                FROM users u
                JOIN user_roles ur ON ur.user_id = u.user_id
                JOIN roles r ON r.role_id = ur.role_id
                WHERE u.is_active = TRUE
                  AND r.role_name = 'admin'
                FOR UPDATE OF u
                """
            )
            active_admins = cur.fetchall()
            if len(active_admins) <= 1:
                raise BusinessRuleError("Cannot deactivate the last active admin.")

        # 1. Deactivate account
        cur.execute(
            """
            UPDATE users
            SET is_active = FALSE,
                deactivated_at = now()
            WHERE user_id = %s
            RETURNING user_id, username, email, is_active, created_at, deactivated_at
            """,
            (target_user_id,),
        )
        updated_user = cur.fetchone()

        # 2. Close all open sessions
        cur.execute(
            """
            UPDATE user_sessions
            SET ended_at = GREATEST(now(), created_at),
                end_reason = 'deactivated'
            WHERE user_id = %s
              AND ended_at IS NULL
            """,
            (target_user_id,),
        )
        sessions_closed = cur.rowcount

        # 3. Handle active teams where the user is captain
        cur.execute(
            """
            SELECT team_id
            FROM teams
            WHERE captain_id = %s
              AND status = 'active'
            ORDER BY team_id ASC
            FOR UPDATE
            """,
            (target_user_id,),
        )
        captained_teams = [row["team_id"] for row in cur.fetchall()]

        for team_id in captained_teams:
            cur.execute(
                """
                SELECT user_id
                FROM team_memberships
                WHERE team_id = %s
                  AND user_id <> %s
                  AND left_at IS NULL
                ORDER BY joined_at ASC, membership_id ASC
                LIMIT 1
                """,
                (team_id, target_user_id),
            )
            successor = cur.fetchone()

            if successor is not None:
                cur.execute(
                    """
                    UPDATE teams
                    SET captain_id = %s
                    WHERE team_id = %s
                    """,
                    (successor["user_id"], team_id),
                )
                cur.execute(
                    """
                    UPDATE team_memberships
                    SET left_at = GREATEST(now(), joined_at + INTERVAL '1 microsecond'),
                        leave_reason = 'removed'
                    WHERE team_id = %s
                      AND user_id = %s
                      AND left_at IS NULL
                    """,
                    (team_id, target_user_id),
                )
                teams_transferred.append(
                    {"team_id": team_id, "new_captain_id": successor["user_id"]}
                )
            else:
                cur.execute(
                    """
                    UPDATE teams
                    SET status = 'disbanded',
                        disbanded_at = now()
                    WHERE team_id = %s
                    """,
                    (team_id,),
                )
                cur.execute(
                    """
                    UPDATE team_memberships
                    SET left_at = GREATEST(now(), joined_at + INTERVAL '1 microsecond'),
                        leave_reason = 'team_disbanded'
                    WHERE team_id = %s
                      AND left_at IS NULL
                    """,
                    (team_id,),
                )
                cur.execute(
                    """
                    UPDATE registrations r
                    SET status = 'withdrawn',
                        seed = NULL
                    FROM tournaments t
                    WHERE r.tournament_id = t.tournament_id
                      AND r.team_id = %s
                      AND r.status IN ('pending', 'approved')
                      AND t.status NOT IN ('finished', 'cancelled')
                    """,
                    (team_id,),
                )
                registrations_withdrawn += cur.rowcount
                teams_disbanded.append(team_id)

        # 4. Close any remaining active memberships on non-captained teams
        cur.execute(
            """
            UPDATE team_memberships
            SET left_at = GREATEST(now(), joined_at + INTERVAL '1 microsecond'),
                leave_reason = 'removed'
            WHERE user_id = %s
              AND left_at IS NULL
            """,
            (target_user_id,),
        )

    roles = get_user_roles(target_user_id, conn=db_conn)
    return {
        "user": {
            "user_id": updated_user["user_id"],
            "username": updated_user["username"],
            "email": updated_user["email"],
            "is_active": updated_user["is_active"],
            "created_at": updated_user["created_at"],
            "deactivated_at": updated_user["deactivated_at"],
            "roles": roles,
        },
        "sessions_closed": sessions_closed,
        "teams_transferred": teams_transferred,
        "teams_disbanded": teams_disbanded,
        "registrations_withdrawn": registrations_withdrawn,
    }


# ---------------------------------------------------------------------------
# FR-05: Grant or revoke roles and reassign tournament organizer (C, R, U, D)
# ---------------------------------------------------------------------------


def grant_role(
    target_user_id: int,
    role_name: str,
    granted_by: int,
    conn: psycopg.Connection[Any] | None = None,
) -> dict[str, Any]:
    """Grant a stored role ('organizer' or 'admin', etc.) to a user (FR-05)."""
    clean_role = (role_name or "").strip().lower()
    if clean_role not in ("player", "organizer", "admin"):
        raise UserError("Role must be one of: player, organizer, admin.")

    db_conn = _resolve_conn(conn)
    try:
        with db_conn.transaction(), db_conn.cursor() as cur:
            cur.execute(
                "SELECT user_id, is_active FROM users WHERE user_id = %s FOR UPDATE",
                (target_user_id,),
            )
            user = cur.fetchone()
            if user is None:
                raise NotFoundError(f"User {target_user_id} does not exist.")
            if not user["is_active"]:
                raise BusinessRuleError("Cannot grant a role to a deactivated user.")

            cur.execute(
                """
                INSERT INTO user_roles (user_id, role_id, granted_by)
                SELECT %s, role_id, %s
                FROM roles
                WHERE role_name = %s
                RETURNING user_id, role_id, granted_by, granted_at
                """,
                (target_user_id, granted_by, clean_role),
            )
            inserted = cur.fetchone()
    except pg_errors.UniqueViolation as exc:
        raise DuplicateValueError(f"User already holds the '{clean_role}' role.") from exc

    return {
        "user_id": inserted["user_id"],
        "role_id": inserted["role_id"],
        "role_name": clean_role,
        "granted_by": inserted["granted_by"],
        "granted_at": inserted["granted_at"],
    }


def revoke_role(
    target_user_id: int,
    role_name: str,
    conn: psycopg.Connection[Any] | None = None,
) -> None:
    """Revoke a role from a user by deleting from user_roles (FR-05).

    Enforces:
      * The default 'player' role cannot be revoked.
      * 'organizer' cannot be revoked while the user has unfinished tournaments.
      * 'admin' cannot be revoked from the last active admin.
    """
    clean_role = (role_name or "").strip().lower()
    if clean_role not in ("player", "organizer", "admin"):
        raise UserError("Role must be one of: player, organizer, admin.")
    if clean_role == "player":
        raise BusinessRuleError("The default 'player' role cannot be revoked.")

    db_conn = _resolve_conn(conn)
    with db_conn.transaction(), db_conn.cursor() as cur:
        cur.execute(
            "SELECT user_id, is_active FROM users WHERE user_id = %s FOR UPDATE",
            (target_user_id,),
        )
        user = cur.fetchone()
        if user is None:
            raise NotFoundError(f"User {target_user_id} does not exist.")

        if clean_role == "organizer":
            cur.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM tournaments
                WHERE organizer_id = %s
                  AND status NOT IN ('finished', 'cancelled')
                """,
                (target_user_id,),
            )
            if cur.fetchone()["cnt"] > 0:
                raise BusinessRuleError(
                    "Cannot revoke 'organizer' role while the user has unfinished tournaments."
                )

        if clean_role == "admin" and user["is_active"]:
            cur.execute(
                """
                SELECT u.user_id
                FROM users u
                JOIN user_roles ur ON ur.user_id = u.user_id
                JOIN roles r ON r.role_id = ur.role_id
                WHERE u.is_active = TRUE
                  AND r.role_name = 'admin'
                FOR UPDATE OF u
                """
            )
            active_admins = cur.fetchall()
            if len(active_admins) <= 1 and any(a["user_id"] == target_user_id for a in active_admins):
                raise BusinessRuleError("Cannot revoke 'admin' role from the last active admin.")

        cur.execute(
            """
            DELETE FROM user_roles ur
            USING roles r
            WHERE ur.role_id = r.role_id
              AND ur.user_id = %s
              AND r.role_name = %s
            RETURNING ur.user_id
            """,
            (target_user_id, clean_role),
        )
        if cur.fetchone() is None:
            raise NotFoundError(f"User {target_user_id} does not hold the '{clean_role}' role.")


def reassign_tournament_organizer(
    tournament_id: int,
    new_organizer_id: int,
    conn: psycopg.Connection[Any] | None = None,
) -> dict[str, Any]:
    """Reassign a tournament to another active user with the 'organizer' role (FR-05)."""
    db_conn = _resolve_conn(conn)
    with db_conn.transaction(), db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT tournament_id, name, organizer_id, status
            FROM tournaments
            WHERE tournament_id = %s
            FOR UPDATE
            """,
            (tournament_id,),
        )
        tournament = cur.fetchone()
        if tournament is None:
            raise NotFoundError(f"Tournament {tournament_id} does not exist.")

        cur.execute(
            """
            SELECT u.user_id, u.username, u.is_active
            FROM users u
            JOIN user_roles ur ON ur.user_id = u.user_id
            JOIN roles r ON r.role_id = ur.role_id
            WHERE u.user_id = %s
              AND r.role_name = 'organizer'
            """,
            (new_organizer_id,),
        )
        organizer = cur.fetchone()
        if organizer is None or not organizer["is_active"]:
            raise BusinessRuleError(
                "New organizer must be an active user with the 'organizer' role."
            )

        cur.execute(
            """
            UPDATE tournaments
            SET organizer_id = %s
            WHERE tournament_id = %s
            RETURNING tournament_id, name, organizer_id, status
            """,
            (new_organizer_id, tournament_id),
        )
        updated = cur.fetchone()

    return {
        "tournament_id": updated["tournament_id"],
        "name": updated["name"],
        "previous_organizer_id": tournament["organizer_id"],
        "organizer_id": updated["organizer_id"],
        "organizer_username": organizer["username"],
        "status": updated["status"],
    }
