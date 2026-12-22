"""Team lifecycle and roster rules (FR-005 to FR-010; Q-04).

All queries are raw, parameterized SQL through psycopg 3 (no ORM, no Flask).
"""

from __future__ import annotations

from typing import Any

import psycopg

from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.system.core.guards import ensure_game_exists

from .types import RosterMemberRow, TeamDetailRow, TeamRosterSnapshot, TeamSummaryRow


def get_team_captain_id(conn: psycopg.Connection[Any], team_id: int) -> int:
    """Return the current captain's user_id for ``team_id``, or raise NotFoundError."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT captain_id FROM teams WHERE team_id = %s",
            (team_id,),
        )
        row = cur.fetchone()
    if row is None:
        raise NotFoundError(f"Team {team_id} does not exist.")
    return int(row["captain_id"])


def get_team_roster_snapshot(
    conn: psycopg.Connection[Any],
    team_id: int,
    *,
    for_update: bool = False,
) -> TeamRosterSnapshot:
    """Return a team's core attributes, captain, game team_size, and active roster count.

    Designed for cross-module callers (e.g. tournaments, matches) that need to
    verify captaincy, team status, game match, and full-roster eligibility
    without duplicating raw SQL on teams/games/team_memberships.
    """
    with conn.cursor() as cur:
        if for_update:
            cur.execute(
                """
                SELECT team_id, game_id, name, tag, captain_id, status
                FROM teams
                WHERE team_id = %s
                FOR UPDATE
                """,
                (team_id,),
            )
        else:
            cur.execute(
                """
                SELECT team_id, game_id, name, tag, captain_id, status
                FROM teams
                WHERE team_id = %s
                """,
                (team_id,),
            )
        team = cur.fetchone()
        if team is None:
            raise NotFoundError(f"Team {team_id} does not exist.")

        cur.execute(
            "SELECT team_size FROM games WHERE game_id = %s",
            (team["game_id"],),
        )
        game = cur.fetchone()

        cur.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM team_memberships
            WHERE team_id = %s AND left_at IS NULL
            """,
            (team_id,),
        )
        roster_count = int(cur.fetchone()["cnt"])

    return {
        "team_id": int(team["team_id"]),
        "game_id": int(team["game_id"]),
        "name": team["name"],
        "tag": team["tag"],
        "captain_id": int(team["captain_id"]),
        "status": team["status"],
        "active_roster_size": roster_count,
        "required_team_size": int(game["team_size"]),
    }


def lock_team_for_captain(
    cur: psycopg.Cursor[Any], team_id: int, actor_user_id: int
) -> dict[str, Any]:
    """Lock the team row and verify existence, captain ownership, and active status."""
    cur.execute(
        """
        SELECT team_id, game_id, name, tag, captain_id, status
        FROM teams
        WHERE team_id = %s
        FOR UPDATE
        """,
        (team_id,),
    )
    team = cur.fetchone()
    if team is None:
        raise NotFoundError("team not found")
    if team["captain_id"] != actor_user_id:
        raise AuthorizationError("forbidden")
    if team["status"] != "active":
        raise BusinessRuleError("team is not active")
    return team


def has_active_tournament_registration(cur: psycopg.Cursor[Any], team_id: int) -> bool:
    cur.execute(
        """
        SELECT 1
        FROM registrations r
        JOIN tournaments tr ON tr.tournament_id = r.tournament_id
        WHERE r.team_id = %s
          AND r.status IN ('pending', 'approved')
          AND tr.status NOT IN ('finished', 'cancelled')
        LIMIT 1
        """,
        (team_id,),
    )
    return cur.fetchone() is not None


def reject_other_pending_join_requests_in_game(
    cur: psycopg.Cursor[Any],
    user_id: int,
    game_id: int,
    exclude_request_id: int | None = None,
) -> None:
    cur.execute(
        """
        UPDATE join_requests jr
        SET status = 'rejected', decided_at = now()
        FROM teams t
        WHERE jr.team_id = t.team_id
          AND jr.user_id = %s
          AND t.game_id = %s
          AND jr.status = 'pending'
          AND (%s::INTEGER IS NULL OR jr.request_id <> %s::INTEGER)
        """,
        (user_id, game_id, exclude_request_id, exclude_request_id),
    )


def list_teams(
    conn: psycopg.Connection[Any],
    *,
    q: str | None = None,
    game_id: int | None = None,
    status: str | None = None,
) -> list[TeamSummaryRow]:
    if q is not None and not isinstance(q, str):
        raise ValidationError("q must be a string")
    if status is not None and not isinstance(status, str):
        raise ValidationError("status must be 'active' or 'disbanded'")

    search = (q or "").strip()
    like_term = f"%{search}%" if search else None

    status_norm = (status or "").strip().lower() or None
    if status_norm is not None and status_norm not in ("active", "disbanded"):
        raise ValidationError("status must be 'active' or 'disbanded'")

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                t.team_id,
                t.name AS team_name,
                t.tag,
                g.game_id,
                g.name AS game_name,
                t.captain_id,
                u.username AS captain_username,
                pp.gamertag AS captain_gamertag,
                COUNT(tm.membership_id) AS current_roster_size,
                g.team_size AS max_roster_size,
                t.status,
                t.created_at,
                t.disbanded_at
            FROM teams t
            JOIN games g ON t.game_id = g.game_id
            JOIN users u ON t.captain_id = u.user_id
            LEFT JOIN player_profiles pp ON u.user_id = pp.user_id
            LEFT JOIN team_memberships tm ON t.team_id = tm.team_id AND tm.left_at IS NULL
            WHERE (%s::VARCHAR IS NULL OR t.status = %s::VARCHAR)
              AND (%s::INTEGER IS NULL OR t.game_id = %s::INTEGER)
              AND (%s::VARCHAR IS NULL OR t.name ILIKE %s::VARCHAR OR t.tag ILIKE %s::VARCHAR)
            GROUP BY
                t.team_id, t.name, t.tag, g.game_id, g.name,
                t.captain_id, u.username, pp.gamertag,
                g.team_size, t.status, t.created_at, t.disbanded_at
            ORDER BY (t.status = 'active') DESC, t.created_at DESC
            """,
            (
                status_norm,
                status_norm,
                game_id,
                game_id,
                like_term,
                like_term,
                like_term,
            ),
        )
        return list(cur.fetchall())


def create_team(
    conn: psycopg.Connection[Any],
    *,
    actor_user_id: int,
    game_id: int,
    name: str,
    tag: str,
) -> dict[str, Any]:
    if not isinstance(name, str):
        raise ValidationError("name must be a string")
    if not isinstance(tag, str):
        raise ValidationError("tag must be a string")

    cleaned_name = name.strip()
    cleaned_tag = tag.strip()
    if not cleaned_name or len(cleaned_name) > 60:
        raise ValidationError("name must be between 1 and 60 characters")
    if len(cleaned_tag) < 2 or len(cleaned_tag) > 6:
        raise ValidationError("tag must be between 2 and 6 characters")

    try:
        with conn.transaction():
            with conn.cursor() as cur:
                ensure_game_exists(conn, game_id)

                cur.execute(
                    "SELECT is_active FROM users WHERE user_id = %s FOR UPDATE",
                    (actor_user_id,),
                )
                user_row = cur.fetchone()
                if user_row is None or not user_row["is_active"]:
                    raise AuthorizationError("account is inactive")

                cur.execute(
                    """
                    SELECT 1
                    FROM team_memberships tm
                    JOIN teams t ON tm.team_id = t.team_id
                    WHERE tm.user_id = %s AND tm.left_at IS NULL AND t.game_id = %s
                    LIMIT 1
                    """,
                    (actor_user_id, game_id),
                )
                if cur.fetchone() is not None:
                    raise BusinessRuleError(
                        "player already belongs to an active team in this game"
                    )

                cur.execute(
                    """
                    SELECT 1
                    FROM teams
                    WHERE game_id = %s
                      AND status = 'active'
                      AND (LOWER(name) = LOWER(%s) OR LOWER(tag) = LOWER(%s))
                    LIMIT 1
                    """,
                    (game_id, cleaned_name, cleaned_tag),
                )
                if cur.fetchone() is not None:
                    raise ConflictError(
                        "an active team with this name or tag already exists in this game"
                    )

                cur.execute(
                    """
                    WITH new_team AS (
                        INSERT INTO teams (game_id, name, tag, captain_id)
                        VALUES (%s, %s, %s, %s)
                        RETURNING team_id, game_id, name, tag, captain_id, status, created_at
                    ),
                    captain_member AS (
                        INSERT INTO team_memberships (team_id, user_id, joined_at)
                        SELECT team_id, captain_id, created_at
                        FROM new_team
                    )
                    SELECT * FROM new_team
                    """,
                    (game_id, cleaned_name, cleaned_tag, actor_user_id),
                )
                team = cur.fetchone()
                reject_other_pending_join_requests_in_game(cur, actor_user_id, game_id)
                return team
    except psycopg.errors.UniqueViolation as exc:
        raise ConflictError(
            "a team with this name or tag already exists in this game"
        ) from exc


def get_team_detail(
    conn: psycopg.Connection[Any],
    team_id: int,
) -> tuple[TeamDetailRow, list[RosterMemberRow]]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                t.team_id,
                t.name,
                t.tag,
                t.status,
                t.captain_id,
                u.username AS captain_username,
                pp.gamertag AS captain_gamertag,
                t.created_at,
                t.disbanded_at,
                g.game_id,
                g.name AS game_name,
                g.team_size AS max_roster_size
            FROM teams t
            JOIN games g ON t.game_id = g.game_id
            JOIN users u ON t.captain_id = u.user_id
            LEFT JOIN player_profiles pp ON u.user_id = pp.user_id
            WHERE t.team_id = %s
            """,
            (team_id,),
        )
        team = cur.fetchone()
        if team is None:
            raise NotFoundError("team not found")

        cur.execute(
            """
            SELECT
                tm.membership_id,
                tm.user_id,
                u.username,
                pp.gamertag,
                tm.joined_at,
                tm.left_at,
                tm.leave_reason,
                (tm.left_at IS NULL AND tm.user_id = %s) AS is_captain
            FROM team_memberships tm
            JOIN users u ON tm.user_id = u.user_id
            LEFT JOIN player_profiles pp ON u.user_id = pp.user_id
            WHERE tm.team_id = %s
            ORDER BY (tm.left_at IS NULL) DESC, tm.joined_at ASC
            """,
            (team["captain_id"], team_id),
        )
        roster = list(cur.fetchall())
        return team, roster


def remove_member(
    conn: psycopg.Connection[Any],
    *,
    team_id: int,
    actor_user_id: int,
    member_user_id: int,
) -> dict[str, Any]:
    with conn.transaction():
        with conn.cursor() as cur:
            lock_team_for_captain(cur, team_id, actor_user_id)

            if member_user_id == actor_user_id:
                raise ValidationError(
                    "captain cannot remove self; transfer captaincy or disband"
                )

            if has_active_tournament_registration(cur, team_id):
                raise BusinessRuleError(
                    "cannot remove a member while the team has a pending or approved registration in an active tournament"
                )

            cur.execute(
                """
                UPDATE team_memberships
                SET left_at = GREATEST(now(), joined_at),
                    leave_reason = 'removed'
                WHERE team_id = %s AND user_id = %s AND left_at IS NULL
                RETURNING membership_id, team_id, user_id, left_at, leave_reason
                """,
                (team_id, member_user_id),
            )
            row = cur.fetchone()
            if row is None:
                raise NotFoundError("active member not found")
            return row


def transfer_captain(
    conn: psycopg.Connection[Any],
    *,
    team_id: int,
    actor_user_id: int,
    new_captain_id: int,
) -> dict[str, Any]:
    with conn.transaction():
        with conn.cursor() as cur:
            if new_captain_id == actor_user_id:
                raise ValidationError("cannot transfer captaincy to yourself")

            user_ids = sorted({actor_user_id, new_captain_id})
            cur.execute(
                """
                SELECT user_id, is_active
                FROM users
                WHERE user_id = ANY(%s)
                ORDER BY user_id
                FOR UPDATE
                """,
                (user_ids,),
            )
            users_by_id = {row["user_id"]: row for row in cur.fetchall()}
            actor_user = users_by_id.get(actor_user_id)
            if actor_user is None or not actor_user["is_active"]:
                raise AuthorizationError("account is inactive")

            lock_team_for_captain(cur, team_id, actor_user_id)

            cur.execute(
                """
                SELECT tm.membership_id
                FROM team_memberships tm
                WHERE tm.team_id = %s AND tm.user_id = %s AND tm.left_at IS NULL
                FOR UPDATE OF tm
                """,
                (team_id, new_captain_id),
            )
            target = cur.fetchone()
            if target is None:
                raise BusinessRuleError("new captain must be an active team member")
            target_user = users_by_id.get(new_captain_id)
            if target_user is None or not target_user["is_active"]:
                raise BusinessRuleError("new captain must be an active user")

            cur.execute(
                """
                UPDATE teams
                SET captain_id = %s
                WHERE team_id = %s AND status = 'active'
                RETURNING team_id, captain_id, status
                """,
                (new_captain_id, team_id),
            )
            return cur.fetchone()


def disband_team(
    conn: psycopg.Connection[Any],
    *,
    team_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    with conn.transaction():
        with conn.cursor() as cur:
            lock_team_for_captain(cur, team_id, actor_user_id)

            if has_active_tournament_registration(cur, team_id):
                raise BusinessRuleError(
                    "cannot disband a team with a pending or approved registration in an active tournament"
                )

            cur.execute(
                """
                UPDATE teams
                SET status = 'disbanded', disbanded_at = now()
                WHERE team_id = %s AND status = 'active'
                RETURNING team_id, status, disbanded_at
                """,
                (team_id,),
            )
            team = cur.fetchone()

            cur.execute(
                """
                UPDATE team_memberships
                SET left_at = GREATEST(now(), joined_at),
                    leave_reason = 'team_disbanded'
                WHERE team_id = %s AND left_at IS NULL
                """,
                (team_id,),
            )

            cur.execute(
                """
                UPDATE join_requests
                SET status = 'rejected', decided_at = now()
                WHERE team_id = %s AND status = 'pending'
                """,
                (team_id,),
            )
            return team
