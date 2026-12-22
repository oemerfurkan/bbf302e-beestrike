"""Join request rules (FR-011 to FR-013; BS-009, BS-013, BS-014; Q-05).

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

from .teams import reject_other_pending_join_requests_in_game
from .types import JoinRequestQueueRow


def send_join_request(
    conn: psycopg.Connection[Any],
    *,
    team_id: int,
    actor_user_id: int,
    message: str | None = None,
) -> dict[str, Any]:
    cleaned_msg: str | None = None
    if message is not None:
        if not isinstance(message, str):
            raise ValidationError("message must be a string")
        m = message.strip()
        if m:
            if len(m) > 300:
                raise ValidationError("message must be at most 300 characters")
            cleaned_msg = m

    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT is_active FROM users WHERE user_id = %s FOR UPDATE",
                    (actor_user_id,),
                )
                user_row = cur.fetchone()
                if user_row is None or not user_row["is_active"]:
                    raise AuthorizationError("account is inactive")

                cur.execute(
                    """
                    SELECT t.team_id, t.game_id, t.status, g.team_size
                    FROM teams t
                    JOIN games g ON t.game_id = g.game_id
                    WHERE t.team_id = %s
                    FOR UPDATE OF t FOR SHARE OF g
                    """,
                    (team_id,),
                )
                team = cur.fetchone()
                if team is None:
                    raise NotFoundError("team not found")
                if team["status"] != "active":
                    raise BusinessRuleError(
                        "cannot send join request to a disbanded team"
                    )

                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM team_memberships WHERE team_id = %s AND left_at IS NULL",
                    (team_id,),
                )
                if cur.fetchone()["cnt"] >= team["team_size"]:
                    raise BusinessRuleError("team roster is already full")

                cur.execute(
                    """
                    SELECT 1
                    FROM team_memberships
                    WHERE team_id = %s AND user_id = %s AND left_at IS NULL
                    LIMIT 1
                    """,
                    (team_id, actor_user_id),
                )
                if cur.fetchone() is not None:
                    raise BusinessRuleError(
                        "you are already an active member of this team"
                    )

                cur.execute(
                    """
                    SELECT 1
                    FROM team_memberships tm
                    JOIN teams t2 ON tm.team_id = t2.team_id
                    WHERE tm.user_id = %s AND tm.left_at IS NULL AND t2.game_id = %s
                    LIMIT 1
                    """,
                    (actor_user_id, team["game_id"]),
                )
                if cur.fetchone() is not None:
                    raise BusinessRuleError(
                        "player already belongs to an active team in this game"
                    )

                cur.execute(
                    """
                    SELECT 1
                    FROM join_requests
                    WHERE team_id = %s AND user_id = %s AND status = 'pending'
                    LIMIT 1
                    """,
                    (team_id, actor_user_id),
                )
                if cur.fetchone() is not None:
                    raise ConflictError(
                        "you already have a pending join request for this team"
                    )

                cur.execute(
                    """
                    INSERT INTO join_requests (team_id, user_id, message)
                    VALUES (%s, %s, %s)
                    RETURNING request_id, team_id, user_id, message, status, created_at
                    """,
                    (team_id, actor_user_id, cleaned_msg),
                )
                return cur.fetchone()
    except psycopg.errors.UniqueViolation as exc:
        raise ConflictError(
            "you already have a pending join request for this team"
        ) from exc


def list_team_join_requests(
    conn: psycopg.Connection[Any],
    *,
    team_id: int,
    actor_user_id: int,
) -> list[JoinRequestQueueRow]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT team_id, captain_id, status FROM teams WHERE team_id = %s",
            (team_id,),
        )
        team = cur.fetchone()
        if team is None:
            raise NotFoundError("team not found")
        if team["captain_id"] != actor_user_id:
            raise AuthorizationError(
                "only the active team captain can view join requests"
            )
        if team["status"] != "active":
            raise BusinessRuleError("team is not active")

        cur.execute(
            """
            SELECT
                jr.request_id,
                jr.user_id AS requester_id,
                u.username AS requester_username,
                pp.gamertag AS requester_gamertag,
                jr.message,
                jr.created_at,
                (
                    u.is_active
                    AND (SELECT COUNT(*) FROM team_memberships tm WHERE tm.team_id = t.team_id AND tm.left_at IS NULL) < g.team_size
                    AND NOT EXISTS (
                        SELECT 1
                        FROM team_memberships tm2
                        JOIN teams t2 ON tm2.team_id = t2.team_id
                        WHERE tm2.user_id = jr.user_id
                          AND tm2.left_at IS NULL
                          AND t2.game_id = t.game_id
                          AND t2.team_id <> t.team_id
                    )
                ) AS can_accept
            FROM join_requests jr
            JOIN teams t ON jr.team_id = t.team_id
            JOIN games g ON t.game_id = g.game_id
            JOIN users u ON jr.user_id = u.user_id
            LEFT JOIN player_profiles pp ON jr.user_id = pp.user_id
            WHERE t.team_id = %s
              AND jr.status = 'pending'
            ORDER BY jr.created_at ASC
            """,
            (team_id,),
        )
        return list(cur.fetchall())


def decide_join_request(
    conn: psycopg.Connection[Any],
    *,
    request_id: int,
    actor_user_id: int,
    decision: str,
) -> dict[str, Any]:
    if not isinstance(decision, str):
        raise ValidationError("decision must be 'accepted' or 'rejected'")
    dec = decision.strip().lower()
    if dec not in ("accepted", "rejected"):
        raise ValidationError("decision must be 'accepted' or 'rejected'")

    auto_reject_error: str | None = None

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    jr.request_id,
                    jr.team_id,
                    jr.user_id,
                    jr.status,
                    t.captain_id,
                    t.game_id,
                    t.status AS team_status,
                    g.team_size
                FROM join_requests jr
                JOIN teams t ON jr.team_id = t.team_id
                JOIN games g ON t.game_id = g.game_id
                WHERE jr.request_id = %s
                FOR UPDATE OF jr, t FOR SHARE OF g
                """,
                (request_id,),
            )
            req_row = cur.fetchone()
            if req_row is None:
                raise NotFoundError("join request not found")
            if req_row["captain_id"] != actor_user_id:
                raise AuthorizationError("forbidden")
            if req_row["team_status"] != "active":
                raise BusinessRuleError("team is not active")
            if req_row["status"] != "pending":
                raise BusinessRuleError("join request already decided")

            if dec == "rejected":
                cur.execute(
                    """
                    UPDATE join_requests
                    SET status = 'rejected', decided_by = %s, decided_at = now()
                    WHERE request_id = %s
                    RETURNING request_id, status, decided_by, decided_at
                    """,
                    (actor_user_id, request_id),
                )
                return cur.fetchone()

            cur.execute(
                "SELECT is_active FROM users WHERE user_id = %s FOR UPDATE",
                (req_row["user_id"],),
            )
            applicant = cur.fetchone()
            if applicant is None or not applicant["is_active"]:
                cur.execute(
                    """
                    UPDATE join_requests
                    SET status = 'rejected', decided_at = now()
                    WHERE request_id = %s
                    """,
                    (request_id,),
                )
                auto_reject_error = (
                    "requester account is inactive; request automatically rejected"
                )
            else:
                cur.execute(
                    """
                    SELECT 1
                    FROM team_memberships
                    WHERE team_id = %s AND user_id = %s AND left_at IS NULL
                    LIMIT 1
                    """,
                    (req_row["team_id"], req_row["user_id"]),
                )
                if cur.fetchone() is not None:
                    cur.execute(
                        """
                        UPDATE join_requests
                        SET status = 'accepted', decided_by = %s, decided_at = now()
                        WHERE request_id = %s
                        RETURNING request_id, status, decided_by, decided_at
                        """,
                        (actor_user_id, request_id),
                    )
                    return cur.fetchone()

                cur.execute(
                    """
                    SELECT 1
                    FROM team_memberships tm
                    JOIN teams t2 ON tm.team_id = t2.team_id
                    WHERE tm.user_id = %s AND tm.left_at IS NULL AND t2.game_id = %s
                    LIMIT 1
                    """,
                    (req_row["user_id"], req_row["game_id"]),
                )
                if cur.fetchone() is not None:
                    cur.execute(
                        """
                        UPDATE join_requests
                        SET status = 'rejected', decided_at = now()
                        WHERE request_id = %s
                        """,
                        (request_id,),
                    )
                    auto_reject_error = "player is already on an active team for this game; request automatically rejected"
                else:
                    cur.execute(
                        "SELECT COUNT(*) AS cnt FROM team_memberships WHERE team_id = %s AND left_at IS NULL",
                        (req_row["team_id"],),
                    )
                    if cur.fetchone()["cnt"] >= req_row["team_size"]:
                        raise BusinessRuleError("team roster is already full")

                    cur.execute(
                        "INSERT INTO team_memberships (team_id, user_id) VALUES (%s, %s)",
                        (req_row["team_id"], req_row["user_id"]),
                    )
                    cur.execute(
                        """
                        UPDATE join_requests
                        SET status = 'accepted', decided_by = %s, decided_at = now()
                        WHERE request_id = %s
                        RETURNING request_id, status, decided_by, decided_at
                        """,
                        (actor_user_id, request_id),
                    )
                    updated = cur.fetchone()
                    reject_other_pending_join_requests_in_game(
                        cur,
                        req_row["user_id"],
                        req_row["game_id"],
                        exclude_request_id=request_id,
                    )
                    return updated

    if auto_reject_error is not None:
        raise BusinessRuleError(auto_reject_error)
    raise AssertionError("unreachable")
