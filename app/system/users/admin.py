"""Admin user/role management, tournament organizer reassignment, and complex queries Q-01 & Q-02.

Owner:  Ömer Furkan Yürük
Tables: users, roles, user_roles, user_sessions (and cross-module guards/effects on
        teams, team_memberships, tournaments, registrations)
Spec:   docs/users.md (BS-005, BS-008, BS-009, BS-011, BS-013, BS-019,
                       FR-012 to FR-017)
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence

import psycopg
from psycopg import errors as pg_errors
from werkzeug.security import generate_password_hash

from app.system import tournaments as tournaments_system
from app.system.core.errors import (
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ValidationError,
)

from .sessions import get_user_roles
from .types import (
    DEFAULT_SESSION_TIMEOUT_MINUTES,
    MIN_PASSWORD_LENGTH,
    AdminUserListRow,
    BlockedOrganizerRow,
    OrganizerOptionRow,
    ReassignableTournamentRow,
    UserAccountRow,
)


# ---------------------------------------------------------------------------
# Bootstrap administrators (BS-011): granted_by IS NULL -> protected
# ---------------------------------------------------------------------------


def ensure_bootstrap_admins(
    conn: psycopg.Connection[Any],
    admins: Sequence[Mapping[str, Any]],
) -> list[UserAccountRow]:
    """Ensure every configured initial admin exists, is active, and holds bootstrap roles.

    Initial administrators receive 'player', 'organizer', and 'admin' roles with
    ``granted_by = NULL`` so the system can reliably distinguish bootstrap admins
    from later delegated admins and prevent their deactivation or role revocation.
    """
    ensured: list[UserAccountRow] = []
    if not admins:
        return ensured

    for entry in admins:
        username = (entry.get("username") or "").strip()
        password = entry.get("password") or ""
        email = (entry.get("email") or f"{username}@beestrike.local").strip()

        if len(username) < 3 or len(username) > 30:
            raise ValidationError(
                f"Bootstrap admin username '{username}' must be 3–30 characters."
            )
        if not isinstance(password, str) or len(password) < MIN_PASSWORD_LENGTH:
            raise ValidationError(
                f"Bootstrap admin '{username}' password must be at least {MIN_PASSWORD_LENGTH} characters."
            )

        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id, username, email, is_active, created_at, deactivated_at
                FROM users
                WHERE LOWER(username) = LOWER(%s)
                   OR LOWER(email) = LOWER(%s)
                LIMIT 1
                FOR UPDATE
                """,
                (username, email),
            )
            user = cur.fetchone()
            if user is None:
                pw_hash = generate_password_hash(password)
                cur.execute(
                    """
                    INSERT INTO users (username, email, password_hash, is_active)
                    VALUES (%s, %s, %s, TRUE)
                    RETURNING user_id, username, email, is_active, created_at, deactivated_at
                    """,
                    (username, email, pw_hash),
                )
                user = cur.fetchone()
            elif not user["is_active"]:
                cur.execute(
                    """
                    UPDATE users
                    SET is_active = TRUE, deactivated_at = NULL
                    WHERE user_id = %s
                    RETURNING user_id, username, email, is_active, created_at, deactivated_at
                    """,
                    (user["user_id"],),
                )
                user = cur.fetchone()

            for role_name in ("player", "organizer", "admin"):
                cur.execute(
                    """
                    INSERT INTO user_roles (user_id, role_id, granted_by)
                    SELECT %s, role_id, NULL
                    FROM roles
                    WHERE role_name = %s
                    ON CONFLICT (user_id, role_id) DO UPDATE
                    SET granted_by = NULL
                    """,
                    (user["user_id"], role_name),
                )

        ensured.append(
            {
                "user_id": user["user_id"],
                "username": user["username"],
                "email": user["email"],
                "is_active": user["is_active"],
                "created_at": user["created_at"],
                "deactivated_at": user["deactivated_at"],
                "roles": get_user_roles(conn, user["user_id"]),
            }
        )

    return ensured


# ---------------------------------------------------------------------------
# Complex Query Q-01 (FR-014): Admin user list with roles, sessions, team count
# ---------------------------------------------------------------------------


def list_users_for_admin(
    conn: psycopg.Connection[Any],
    search: str | None = None,
    is_active: bool | None = None,
    timeout_minutes: int = DEFAULT_SESSION_TIMEOUT_MINUTES,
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
               COALESCE(
                   BOOL_OR(r.role_name IN ('admin', 'organizer') AND ur.granted_by IS NULL),
                   FALSE
               ) AS is_bootstrap_admin,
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

    with conn.cursor() as cur:
        cur.execute(sql, tuple(params))
        return cur.fetchall()


# ---------------------------------------------------------------------------
# Complex Query Q-02 (FR-014): Blocked organizers + active admin count
# ---------------------------------------------------------------------------


def list_blocked_organizers(
    conn: psycopg.Connection[Any],
) -> list[BlockedOrganizerRow]:
    """Return organizers with unfinished tournaments who cannot be deactivated or demoted (Q-02).

    Includes a scalar subquery reporting the total number of active admins so callers
    can enforce both the unfinished-tournament guard and the last-active-admin guard.
    """
    with conn.cursor() as cur:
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
# FR-015 & FR-016: Deactivate and re-activate user accounts
# ---------------------------------------------------------------------------


def activate_user(
    conn: psycopg.Connection[Any],
    target_user_id: int,
) -> UserAccountRow:
    """Re-activate a previously deactivated user account (FR-016)."""
    with conn.transaction(), conn.cursor() as cur:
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

    roles = get_user_roles(conn, target_user_id)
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
    conn: psycopg.Connection[Any],
    target_user_id: int,
) -> dict[str, Any]:
    """Deactivate a user account in a single atomic transaction (FR-015).

    Checks:
      1. User exists and is currently active.
      2. User does not organize any unfinished tournament (status NOT IN finished/cancelled).
      3. User is not the last active admin.
      4. User is not the sole active member of an active team that has an unfinished
         ('pending' or 'scheduled') match in an 'ongoing' tournament (FR-015 #4).

    Effects (atomic):
      * Sets users.is_active = FALSE, deactivated_at = now().
      * Ends all open sessions with end_reason = 'deactivated'.
      * For each active team captained by the user: transfers captaincy to the
        longest-standing active member, or disbands the team, rejects its pending
        join requests, and withdraws its pending/approved registrations in
        pre-start tournaments ('draft', 'registration_open', 'registration_closed')
        per tournaments.md FR-012.
      * Closes all remaining active team memberships of the user and rejects the
        user's own pending join requests.
    """
    teams_transferred: list[dict[str, int]] = []
    teams_disbanded: list[int] = []
    registrations_withdrawn = 0
    join_requests_rejected = 0

    with conn.transaction(), conn.cursor() as cur:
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

        # Guard 0 (BS-011): bootstrap admin accounts (granted_by IS NULL on admin/organizer)
        # cannot be deactivated.
        cur.execute(
            """
            SELECT 1
            FROM user_roles ur
            JOIN roles r ON r.role_id = ur.role_id
            WHERE ur.user_id = %s
              AND r.role_name IN ('admin', 'organizer')
              AND ur.granted_by IS NULL
            LIMIT 1
            """,
            (target_user_id,),
        )
        if cur.fetchone() is not None:
            raise BusinessRuleError(
                "Cannot deactivate a bootstrap administrator account."
            )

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

        # Lock all active teams where the user is currently an active member (TOCTOU guard)
        cur.execute(
            """
            SELECT t.team_id
            FROM teams t
            JOIN team_memberships tm
              ON tm.team_id = t.team_id
             AND tm.user_id = %s
             AND tm.left_at IS NULL
            WHERE t.status = 'active'
            ORDER BY t.team_id ASC
            FOR UPDATE OF t
            """,
            (target_user_id,),
        )
        cur.fetchall()

        # Guard 3 (FR-015 #4): sole active member of an active team with an unfinished
        # match ('pending' or 'scheduled') in an 'ongoing' tournament cannot be deactivated.
        cur.execute(
            """
            SELECT t.team_id, tr.tournament_id
            FROM team_memberships tm
            JOIN teams t
              ON t.team_id = tm.team_id
             AND t.status = 'active'
            JOIN matches m
              ON t.team_id IN (m.team1_id, m.team2_id)
             AND m.status IN ('pending', 'scheduled')
            JOIN tournaments tr
              ON tr.tournament_id = m.tournament_id
             AND tr.status = 'ongoing'
            WHERE tm.user_id = %s
              AND tm.left_at IS NULL
              AND NOT EXISTS (
                  SELECT 1
                  FROM team_memberships tm_other
                  JOIN users u_other
                    ON u_other.user_id = tm_other.user_id
                   AND u_other.is_active = TRUE
                  WHERE tm_other.team_id = t.team_id
                    AND tm_other.user_id <> %s
                    AND tm_other.left_at IS NULL
              )
            LIMIT 1
            """,
            (target_user_id, target_user_id),
        )
        if cur.fetchone() is not None:
            raise BusinessRuleError(
                "Cannot deactivate the sole active member of a team with unfinished "
                "matches in an ongoing tournament."
            )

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
                SELECT tm.user_id
                FROM team_memberships tm
                JOIN users u
                  ON u.user_id = tm.user_id
                 AND u.is_active = TRUE
                WHERE tm.team_id = %s
                  AND tm.user_id <> %s
                  AND tm.left_at IS NULL
                ORDER BY tm.joined_at ASC, tm.membership_id ASC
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
                    SET left_at = GREATEST(now(), joined_at),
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
                    SET left_at = GREATEST(now(), joined_at),
                        leave_reason = 'team_disbanded'
                    WHERE team_id = %s
                      AND left_at IS NULL
                    """,
                    (team_id,),
                )
                cur.execute(
                    """
                    UPDATE join_requests
                    SET status = 'rejected',
                        decided_at = now()
                    WHERE team_id = %s
                      AND status = 'pending'
                    """,
                    (team_id,),
                )
                join_requests_rejected += cur.rowcount

                registrations_withdrawn += (
                    tournaments_system.withdraw_team_prestart_registrations(
                        conn, team_id
                    )
                )
                teams_disbanded.append(team_id)

        # 4. Close any remaining active memberships on non-captained teams
        cur.execute(
            """
            UPDATE team_memberships
            SET left_at = GREATEST(now(), joined_at),
                leave_reason = 'removed'
            WHERE user_id = %s
              AND left_at IS NULL
            """,
            (target_user_id,),
        )

        # 5. Reject any pending join requests submitted by the deactivated user (teams.md FR-014)
        cur.execute(
            """
            UPDATE join_requests
            SET status = 'rejected',
                decided_at = now()
            WHERE user_id = %s
              AND status = 'pending'
            """,
            (target_user_id,),
        )
        join_requests_rejected += cur.rowcount

    roles = get_user_roles(conn, target_user_id)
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
        "join_requests_rejected": join_requests_rejected,
    }


# ---------------------------------------------------------------------------
# FR-012, FR-013 & FR-017: Grant/revoke roles and reassign tournament organizer
# ---------------------------------------------------------------------------


def grant_role(
    conn: psycopg.Connection[Any],
    target_user_id: int,
    role_name: str,
    granted_by: int,
) -> dict[str, Any]:
    """Grant a stored role ('organizer' or 'admin', etc.) to an active user (FR-012)."""
    clean_role = (role_name or "").strip().lower()
    if clean_role not in ("player", "organizer", "admin"):
        raise ValidationError("Role must be one of: player, organizer, admin.")

    try:
        with conn.transaction(), conn.cursor() as cur:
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
        raise ConflictError(f"User already holds the '{clean_role}' role.") from exc

    return {
        "user_id": inserted["user_id"],
        "role_id": inserted["role_id"],
        "role_name": clean_role,
        "granted_by": inserted["granted_by"],
        "granted_at": inserted["granted_at"],
    }


def revoke_role(
    conn: psycopg.Connection[Any],
    target_user_id: int,
    role_name: str,
) -> None:
    """Revoke a role from a user by deleting from user_roles (FR-013).

    Enforces:
      * The default 'player' role cannot be revoked.
      * 'organizer' cannot be revoked while the user has unfinished tournaments.
      * 'admin' cannot be revoked from the last active admin.
    """
    clean_role = (role_name or "").strip().lower()
    if clean_role not in ("player", "organizer", "admin"):
        raise ValidationError("Role must be one of: player, organizer, admin.")
    if clean_role == "player":
        raise BusinessRuleError("The default 'player' role cannot be revoked.")

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            "SELECT user_id, is_active FROM users WHERE user_id = %s FOR UPDATE",
            (target_user_id,),
        )
        user = cur.fetchone()
        if user is None:
            raise NotFoundError(f"User {target_user_id} does not exist.")

        # BS-011: bootstrap admin/organizer roles (granted_by IS NULL) cannot be revoked
        cur.execute(
            """
            SELECT ur.granted_by
            FROM user_roles ur
            JOIN roles r ON r.role_id = ur.role_id
            WHERE ur.user_id = %s
              AND r.role_name = %s
            """,
            (target_user_id, clean_role),
        )
        role_row = cur.fetchone()
        if role_row is None:
            raise NotFoundError(
                f"User {target_user_id} does not hold the '{clean_role}' role."
            )
        if clean_role in ("admin", "organizer") and role_row["granted_by"] is None:
            raise BusinessRuleError(
                f"Cannot revoke the bootstrap '{clean_role}' role from an initial administrator."
            )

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
            if len(active_admins) <= 1 and any(
                a["user_id"] == target_user_id for a in active_admins
            ):
                raise BusinessRuleError(
                    "Cannot revoke 'admin' role from the last active admin."
                )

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
            raise NotFoundError(
                f"User {target_user_id} does not hold the '{clean_role}' role."
            )


def list_reassignable_tournaments(
    conn: psycopg.Connection[Any],
) -> list[ReassignableTournamentRow]:
    """List unfinished tournaments eligible for organizer reassignment (FR-017)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT tr.tournament_id,
                   tr.name,
                   g.name AS game_name,
                   tr.status,
                   tr.organizer_id,
                   u.username AS organizer_username
            FROM tournaments tr
            JOIN games g ON g.game_id = tr.game_id
            JOIN users u ON u.user_id = tr.organizer_id
            WHERE tr.status NOT IN ('finished', 'cancelled')
            ORDER BY tr.start_date ASC, tr.tournament_id ASC
            """
        )
        return cur.fetchall()


def list_active_organizers(
    conn: psycopg.Connection[Any],
) -> list[OrganizerOptionRow]:
    """List active users holding the 'organizer' role for reassignment pickers (FR-017)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT u.user_id,
                   u.username,
                   u.email
            FROM users u
            JOIN user_roles ur ON ur.user_id = u.user_id
            JOIN roles r ON r.role_id = ur.role_id
            WHERE u.is_active = TRUE
              AND r.role_name = 'organizer'
            ORDER BY u.username ASC, u.user_id ASC
            """
        )
        return cur.fetchall()


def reassign_tournament_organizer(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    new_organizer_id: int,
) -> dict[str, Any]:
    """Reassign an unfinished tournament to another active user with the 'organizer' role (FR-017)."""
    with conn.transaction(), conn.cursor() as cur:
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
        if tournament["status"] in ("finished", "cancelled"):
            raise BusinessRuleError(
                "Cannot reassign organizer of a finished or cancelled tournament."
            )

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
