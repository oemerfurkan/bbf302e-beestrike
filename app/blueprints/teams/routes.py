"""Teams and games routes (Milestone 3 Step 1 fixes).

Owner:  Doğukan Duran
Tables: games, teams, team_memberships, join_requests
Spec:   docs/teams.md (FR-001, FR-002, FR-005 to FR-013; BS-001 to BS-014)
Complex Queries: Q-04, Q-05

All queries are raw, parameterized SQL through app.db (no ORM).
"""
from __future__ import annotations

from typing import Any

import psycopg
from flask import jsonify, request

from app import db
from app.blueprints.users.routes import get_current_user, login_required, role_required

from . import bp

# ---------------------------------------------------------------------------
# Validation & transactional helpers
# ---------------------------------------------------------------------------


def _is_strict_int(value: Any) -> bool:
    """Return True for integers only (excluding Python bool)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_string_field(
    data: dict[str, Any],
    field: str,
    *,
    required: bool,
    min_len: int = 1,
    max_len: int | None = None,
) -> tuple[str | None, str | None]:
    raw = data.get(field)
    if raw is None:
        if required:
            return None, f"{field} is required"
        return None, None
    if not isinstance(raw, str):
        return None, f"{field} must be a string"

    cleaned = raw.strip()
    if not cleaned:
        if required:
            return None, f"{field} is required"
        return None, None
    if len(cleaned) < min_len:
        return None, f"{field} must be at least {min_len} characters"
    if max_len is not None and len(cleaned) > max_len:
        return None, f"{field} must be at most {max_len} characters"
    return cleaned, None


def _lock_team_for_captain(
    cur, team_id: int, user_id: int
) -> tuple[dict[str, Any] | None, tuple[Any, int] | None]:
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
        return None, (jsonify({"error": "team not found"}), 404)
    if team["captain_id"] != user_id:
        return None, (jsonify({"error": "forbidden"}), 403)
    if team["status"] != "active":
        return None, (jsonify({"error": "team is not active"}), 409)
    return team, None


def _has_active_tournament_registration(cur, team_id: int) -> bool:
    """Return True if the team has a pending/approved registration in an unfinished, non-cancelled tournament."""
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


def _reject_other_pending_join_requests_in_game(
    cur,
    user_id: int,
    game_id: int,
    exclude_request_id: int | None = None,
) -> None:
    """Auto-reject a player's other pending join requests for teams in the same game."""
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


# ---------------------------------------------------------------------------
# FR-001, FR-002 (BS-001): Game catalog (list & admin create)
# ---------------------------------------------------------------------------


@bp.route("/games", methods=["GET"])
def list_games():
    rows = db.query_all(
        """
        SELECT game_id, name, genre, team_size, created_at
        FROM games
        ORDER BY name ASC
        """
    )
    return jsonify({"games": [dict(r) for r in rows]}), 200


@bp.route("/games", methods=["POST"])
@role_required("admin")
def create_game():
    data = request.get_json(silent=True) or {}
    name, err = _parse_string_field(data, "name", required=True, min_len=1, max_len=80)
    if err:
        return jsonify({"error": err}), 400

    genre, err = _parse_string_field(data, "genre", required=False, min_len=1, max_len=40)
    if err:
        return jsonify({"error": err}), 400

    team_size = data.get("team_size")
    if not _is_strict_int(team_size) or not (1 <= team_size <= 10):
        return jsonify({"error": "team_size must be an integer between 1 and 10"}), 400

    conn = db.get_db()
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                # BS-001: Case-insensitive game name uniqueness
                cur.execute(
                    "SELECT 1 FROM games WHERE LOWER(name) = LOWER(%s) LIMIT 1",
                    (name,),
                )
                if cur.fetchone() is not None:
                    return jsonify({"error": "a game with this name already exists"}), 409

                cur.execute(
                    """
                    INSERT INTO games (name, genre, team_size)
                    VALUES (%s, %s, %s)
                    RETURNING game_id, name, genre, team_size, created_at
                    """,
                    (name, genre, team_size),
                )
                row = cur.fetchone()
    except psycopg.errors.UniqueViolation:
        return jsonify({"error": "a game with this name already exists"}), 409

    return jsonify({"game": dict(row)}), 201

@bp.route("/games/<int:game_id>", methods=["PUT"])
@role_required("admin")
def update_game(game_id: int):
    data = request.get_json(silent=True) or {}
    name, err = _parse_string_field(data, "name", required=True, min_len=1, max_len=80)
    if err:
        return jsonify({"error": err}), 400

    genre, err = _parse_string_field(data, "genre", required=False, min_len=1, max_len=40)
    if err:
        return jsonify({"error": err}), 400

    team_size = data.get("team_size")
    if not _is_strict_int(team_size) or not (1 <= team_size <= 10):
        return jsonify({"error": "team_size must be an integer between 1 and 10"}), 400

    conn = db.get_db()
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT game_id, name, genre, team_size
                    FROM games
                    WHERE game_id = %s
                    FOR UPDATE
                    """,
                    (game_id,),
                )
                existing = cur.fetchone()
                if existing is None:
                    return jsonify({"error": "game not found"}), 404

                # BS-001: Case-insensitive uniqueness excluding this game
                cur.execute(
                    """
                    SELECT 1
                    FROM games
                    WHERE LOWER(name) = LOWER(%s) AND game_id <> %s
                    LIMIT 1
                    """,
                    (name, game_id),
                )
                if cur.fetchone() is not None:
                    return jsonify({"error": "a game with this name already exists"}), 409

                if team_size != existing["team_size"]:
                    # FR-003: Cannot change team_size while an unfinished, non-cancelled tournament exists
                    cur.execute(
                        """
                        SELECT 1
                        FROM tournaments
                        WHERE game_id = %s
                          AND status NOT IN ('finished', 'cancelled')
                        LIMIT 1
                        """,
                        (game_id,),
                    )
                    if cur.fetchone() is not None:
                        return jsonify(
                            {
                                "error": "cannot change team_size while an active tournament exists for this game"
                            }
                        ), 409

                    # FR-003: Cannot lower team_size below any active team's current roster count
                    cur.execute(
                        """
                        SELECT COALESCE(MAX(roster_count), 0) AS max_roster
                        FROM (
                            SELECT COUNT(tm.membership_id) AS roster_count
                            FROM teams t
                            LEFT JOIN team_memberships tm
                              ON tm.team_id = t.team_id AND tm.left_at IS NULL
                            WHERE t.game_id = %s AND t.status = 'active'
                            GROUP BY t.team_id
                        ) sub
                        """,
                        (game_id,),
                    )
                    max_roster = cur.fetchone()["max_roster"]
                    if team_size < max_roster:
                        return jsonify(
                            {
                                "error": f"team_size cannot be lower than the largest active roster ({max_roster})"
                            }
                        ), 409

                cur.execute(
                    """
                    UPDATE games
                    SET name = %s, genre = %s, team_size = %s
                    WHERE game_id = %s
                    RETURNING game_id, name, genre, team_size, created_at
                    """,
                    (name, genre, team_size, game_id),
                )
                row = cur.fetchone()
    except psycopg.errors.UniqueViolation:
        return jsonify({"error": "a game with this name already exists"}), 409

    return jsonify({"game": dict(row)}), 200


@bp.route("/games/<int:game_id>", methods=["DELETE"])
@role_required("admin")
def delete_game(game_id: int):
    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "SELECT game_id FROM games WHERE game_id = %s FOR UPDATE",
                (game_id,),
            )
            if cur.fetchone() is None:
                return jsonify({"error": "game not found"}), 404

            # BS-002 / FR-004: Reject deletion if any team or tournament references the game
            cur.execute(
                "SELECT 1 FROM teams WHERE game_id = %s LIMIT 1",
                (game_id,),
            )
            if cur.fetchone() is not None:
                return jsonify(
                    {"error": "cannot delete game because teams reference it"}
                ), 409

            cur.execute(
                "SELECT 1 FROM tournaments WHERE game_id = %s LIMIT 1",
                (game_id,),
            )
            if cur.fetchone() is not None:
                return jsonify(
                    {"error": "cannot delete game because tournaments reference it"}
                ), 409

            cur.execute("DELETE FROM games WHERE game_id = %s", (game_id,))

    return jsonify({"deleted": True, "game_id": game_id}), 200
# ---------------------------------------------------------------------------
# FR-005, FR-006, FR-007, Q-04: Team search, creation, and detail/roster
# ---------------------------------------------------------------------------


@bp.route("", methods=["GET"])
@bp.route("/", methods=["GET"])
def list_teams():
    search_raw = (request.args.get("q") or "").strip()
    like_term = f"%{search_raw}%" if search_raw else None

    game_id_raw = request.args.get("game_id")
    game_id: int | None = None
    if game_id_raw is not None and game_id_raw != "":
        try:
            game_id = int(game_id_raw)
        except ValueError:
            return jsonify({"error": "game_id must be an integer"}), 400

    status_raw = (request.args.get("status") or "").strip().lower() or None
    if status_raw is not None and status_raw not in ("active", "disbanded"):
        return jsonify({"error": "status must be 'active' or 'disbanded'"}), 400

    # Complex Query Q-04: Team search with active roster fill count (FR-006)
    rows = db.query_all(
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
        (status_raw, status_raw, game_id, game_id, like_term, like_term, like_term),
    )
    return jsonify({"teams": [dict(r) for r in rows]}), 200


@bp.route("", methods=["POST"])
@bp.route("/", methods=["POST"])
@login_required
def create_team():
    user = get_current_user()
    data = request.get_json(silent=True) or {}

    game_id = data.get("game_id")
    if not _is_strict_int(game_id) or game_id <= 0:
        return jsonify({"error": "game_id (positive int) is required"}), 400

    name, err = _parse_string_field(data, "name", required=True, min_len=1, max_len=60)
    if err:
        return jsonify({"error": err}), 400

    tag, err = _parse_string_field(data, "tag", required=True, min_len=2, max_len=6)
    if err:
        return jsonify({"error": err}), 400

    conn = db.get_db()
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                # BS-003: Verify selected game exists
                cur.execute("SELECT game_id FROM games WHERE game_id = %s", (game_id,))
                if cur.fetchone() is None:
                    return jsonify({"error": "game not found"}), 404

                # BS-014: Serialize per-user membership creation to prevent TOCTOU
                cur.execute(
                    "SELECT is_active FROM users WHERE user_id = %s FOR UPDATE",
                    (user["user_id"],),
                )
                user_row = cur.fetchone()
                if user_row is None or not user_row["is_active"]:
                    return jsonify({"error": "account is inactive"}), 403

                # BS-009: One active team per player per game
                cur.execute(
                    """
                    SELECT 1
                    FROM team_memberships tm
                    JOIN teams t ON tm.team_id = t.team_id
                    WHERE tm.user_id = %s AND tm.left_at IS NULL AND t.game_id = %s
                    LIMIT 1
                    """,
                    (user["user_id"], game_id),
                )
                if cur.fetchone() is not None:
                    return jsonify(
                        {"error": "player already belongs to an active team in this game"}
                    ), 409

                # BS-005: Case-insensitive uniqueness among active teams in this game
                cur.execute(
                    """
                    SELECT 1
                    FROM teams
                    WHERE game_id = %s
                      AND status = 'active'
                      AND (LOWER(name) = LOWER(%s) OR LOWER(tag) = LOWER(%s))
                    LIMIT 1
                    """,
                    (game_id, name, tag),
                )
                if cur.fetchone() is not None:
                    return jsonify(
                        {"error": "an active team with this name or tag already exists in this game"}
                    ), 409

                # FR-005 Atomic CTE: create team + insert captain into active roster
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
                    (game_id, name, tag, user["user_id"]),
                )
                team = cur.fetchone()

                # FR-005 Effect 3: Auto-reject creator's pending join requests in the same game
                _reject_other_pending_join_requests_in_game(cur, user["user_id"], game_id)
    except psycopg.errors.UniqueViolation:
        return jsonify({"error": "a team with this name or tag already exists in this game"}), 409

    return jsonify({"team": dict(team)}), 201


@bp.route("/<int:team_id>", methods=["GET"])
def get_team_detail(team_id: int):
    team = db.query_one(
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
    if team is None:
        return jsonify({"error": "team not found"}), 404

    roster = db.query_all(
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
    return jsonify({"team": dict(team), "roster": [dict(r) for r in roster]}), 200


# ---------------------------------------------------------------------------
# FR-011, FR-012, FR-013, Q-05: Join requests (submit, captain queue, decide)
# ---------------------------------------------------------------------------


@bp.route("/<int:team_id>/join-requests", methods=["POST"])
@login_required
def send_join_request(team_id: int):
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    message, err = _parse_string_field(data, "message", required=False, min_len=1, max_len=300)
    if err:
        return jsonify({"error": err}), 400

    conn = db.get_db()
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                # Lock team first, then user (consistent lock ordering with decide_join_request)
                cur.execute(
                    """
                    SELECT t.team_id, t.game_id, t.status, g.team_size
                    FROM teams t
                    JOIN games g ON t.game_id = g.game_id
                    WHERE t.team_id = %s
                    FOR UPDATE OF t
                    """,
                    (team_id,),
                )
                team = cur.fetchone()
                if team is None:
                    return jsonify({"error": "team not found"}), 404
                if team["status"] != "active":
                    return jsonify({"error": "cannot send join request to a disbanded team"}), 409

                cur.execute(
                    "SELECT is_active FROM users WHERE user_id = %s FOR UPDATE",
                    (user["user_id"],),
                )
                user_row = cur.fetchone()
                if user_row is None or not user_row["is_active"]:
                    return jsonify({"error": "account is inactive"}), 403

                # FR-011 #1: Team roster must not be full
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM team_memberships WHERE team_id = %s AND left_at IS NULL",
                    (team_id,),
                )
                if cur.fetchone()["cnt"] >= team["team_size"]:
                    return jsonify({"error": "team roster is already full"}), 409

                # FR-011 #2: Requester must not already be an active member of this team
                cur.execute(
                    """
                    SELECT 1
                    FROM team_memberships
                    WHERE team_id = %s AND user_id = %s AND left_at IS NULL
                    LIMIT 1
                    """,
                    (team_id, user["user_id"]),
                )
                if cur.fetchone() is not None:
                    return jsonify({"error": "you are already an active member of this team"}), 409

                # FR-011 #3 (BS-009): Requester must not be on another active team in this game
                cur.execute(
                    """
                    SELECT 1
                    FROM team_memberships tm
                    JOIN teams t2 ON tm.team_id = t2.team_id
                    WHERE tm.user_id = %s AND tm.left_at IS NULL AND t2.game_id = %s
                    LIMIT 1
                    """,
                    (user["user_id"], team["game_id"]),
                )
                if cur.fetchone() is not None:
                    return jsonify(
                        {"error": "player already belongs to an active team in this game"}
                    ), 409

                # FR-011 #4 (BS-013): At most one pending join request per player per team
                cur.execute(
                    """
                    SELECT 1
                    FROM join_requests
                    WHERE team_id = %s AND user_id = %s AND status = 'pending'
                    LIMIT 1
                    """,
                    (team_id, user["user_id"]),
                )  
                if cur.fetchone() is not None:
                    return jsonify(
                        {"error": "you already have a pending join request for this team"}
                    ), 409

                cur.execute(
                    """
                    INSERT INTO join_requests (team_id, user_id, message)
                    VALUES (%s, %s, %s)
                    RETURNING request_id, team_id, user_id, message, status, created_at
                    """,
                    (team_id, user["user_id"], message),
                )
                row = cur.fetchone()
    except psycopg.errors.UniqueViolation:
        return jsonify({"error": "you already have a pending join request for this team"}), 409

    return jsonify({"join_request": dict(row)}), 201


@bp.route("/<int:team_id>/join-requests", methods=["GET"])
@login_required
def list_team_join_requests(team_id: int):
    user = get_current_user()
    conn = db.get_db()
    with conn.cursor() as cur:
        cur.execute(
            "SELECT team_id, captain_id, status FROM teams WHERE team_id = %s",
            (team_id,),
        )
        team = cur.fetchone()
        if team is None:
            return jsonify({"error": "team not found"}), 404
        if team["captain_id"] != user["user_id"]:
            return jsonify({"error": "only the active team captain can view join requests"}), 403
        if team["status"] != "active":
            return jsonify({"error": "team is not active"}), 409

        # Complex Query Q-05: Pending join requests with live acceptability flag (FR-012)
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
        rows = cur.fetchall()

    return jsonify({"join_requests": [dict(r) for r in rows]}), 200


@bp.route("/join-requests/<int:request_id>/decide", methods=["POST"])
@login_required
def decide_join_request(request_id: int):
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    decision, err = _parse_string_field(data, "decision", required=True)
    if err or decision is None:
        return jsonify({"error": "decision must be 'accepted' or 'rejected'"}), 400
    decision = decision.lower()
    if decision not in ("accepted", "rejected"):
        return jsonify({"error": "decision must be 'accepted' or 'rejected'"}), 400

    conn = db.get_db()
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
                FOR UPDATE OF jr, t
                """,
                (request_id,),
            )
            req_row = cur.fetchone()
            if req_row is None:
                return jsonify({"error": "join request not found"}), 404
            if req_row["captain_id"] != user["user_id"]:
                return jsonify({"error": "forbidden"}), 403
            if req_row["team_status"] != "active":
                return jsonify({"error": "team is not active"}), 409
            if req_row["status"] != "pending":
                return jsonify({"error": "join request already decided"}), 409

            if decision == "rejected":
                cur.execute(
                    """
                    UPDATE join_requests
                    SET status = 'rejected', decided_by = %s, decided_at = now()
                    WHERE request_id = %s
                    RETURNING request_id, status, decided_by, decided_at
                    """,
                    (user["user_id"], request_id),
                )
                updated = cur.fetchone()
                return jsonify({"join_request": dict(updated)}), 200

            # BS-014: Lock applicant user row to prevent cross-team concurrent acceptance races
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
                    RETURNING request_id, status, decided_by, decided_at
                    """,
                    (request_id,),
                )
                auto_rejected = cur.fetchone()
                return (
                    jsonify(
                        {
                            "error": "requester account is inactive; request automatically rejected",
                            "join_request": dict(auto_rejected),
                        }
                    ),
                    409,
                )

            # FR-013 Accept #1: Already an active member of this team -> mark accepted without duplicating membership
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
                    (user["user_id"], request_id),
                )
                updated = cur.fetchone()
                return jsonify({"join_request": dict(updated)}), 200

            # FR-013 Accept #2: On another active team in same game -> auto-reject this request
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
                    RETURNING request_id, status, decided_by, decided_at
                    """,
                    (request_id,),
                )
                auto_rejected = cur.fetchone()
                return (
                    jsonify(
                        {
                            "error": "player is already on an active team for this game; request automatically rejected",
                            "join_request": dict(auto_rejected),
                        }
                    ),
                    409,
                )

            # FR-013 Accept #3: Roster full -> keep request pending
            cur.execute(
                "SELECT COUNT(*) AS cnt FROM team_memberships WHERE team_id = %s AND left_at IS NULL",
                (req_row["team_id"],),
            )
            if cur.fetchone()["cnt"] >= req_row["team_size"]:
                return jsonify({"error": "team roster is already full"}), 409

            # FR-013 Accept #4: Add membership, mark accepted, auto-reject other pending requests in same game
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
                (user["user_id"], request_id),
            )
            updated = cur.fetchone()
            _reject_other_pending_join_requests_in_game(
                cur,
                req_row["user_id"],
                req_row["game_id"],
                exclude_request_id=request_id,
            )

    return jsonify({"join_request": dict(updated)}), 200


# ---------------------------------------------------------------------------
# FR-008, FR-009, FR-010: Remove member, transfer captaincy, disband team
# ---------------------------------------------------------------------------


@bp.route("/<int:team_id>/members/<int:member_user_id>/remove", methods=["POST"])
@login_required
def remove_member(team_id: int, member_user_id: int):
    user = get_current_user()
    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            _, err_resp = _lock_team_for_captain(cur, team_id, user["user_id"])
            if err_resp is not None:
                return err_resp

            # FR-008 Constraint 1: Captain cannot remove self
            if member_user_id == user["user_id"]:
                return (
                    jsonify(
                        {"error": "captain cannot remove self; transfer captaincy or disband"}
                    ),
                    400,
                )

            # FR-008 Constraint 2: Block removal during active tournament registrations
            if _has_active_tournament_registration(cur, team_id):
                return (
                    jsonify(
                        {
                            "error": "cannot remove a member while the team has a pending or approved registration in an active tournament"
                        }
                    ),
                    409,
                )

            cur.execute(
                """
                UPDATE team_memberships
                SET left_at = GREATEST(clock_timestamp(), joined_at + interval '1 microsecond'),
                    leave_reason = 'removed'
                WHERE team_id = %s AND user_id = %s AND left_at IS NULL
                RETURNING membership_id, team_id, user_id, left_at, leave_reason
                """,
                (team_id, member_user_id),
            )
            row = cur.fetchone()
            if row is None:
                return jsonify({"error": "active member not found"}), 404

    return jsonify({"membership": dict(row)}), 200


@bp.route("/<int:team_id>/captain", methods=["PATCH"])
@login_required
def transfer_captain(team_id: int):
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    new_captain_id = data.get("captain_id")
    if not _is_strict_int(new_captain_id) or new_captain_id <= 0:
        return jsonify({"error": "captain_id (positive int) is required"}), 400

    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            _, err_resp = _lock_team_for_captain(cur, team_id, user["user_id"])
            if err_resp is not None:
                return err_resp

            # FR-009: Captain cannot transfer captaincy to self
            if new_captain_id == user["user_id"]:
                return jsonify({"error": "cannot transfer captaincy to yourself"}), 400

            # FR-009 & BS-008: New captain must be an active member with an active account
            cur.execute(
                """
                SELECT u.is_active
                FROM team_memberships tm
                JOIN users u ON u.user_id = tm.user_id
                WHERE tm.team_id = %s AND tm.user_id = %s AND tm.left_at IS NULL
                FOR UPDATE OF tm, u
                """,
                (team_id, new_captain_id),
            )
            target = cur.fetchone()
            if target is None:
                return jsonify({"error": "new captain must be an active team member"}), 409
            if not target["is_active"]:
                return jsonify({"error": "new captain must be an active user"}), 409

            cur.execute(
                """
                UPDATE teams
                SET captain_id = %s
                WHERE team_id = %s AND status = 'active'
                RETURNING team_id, captain_id, status
                """,
                (new_captain_id, team_id),
            )
            updated = cur.fetchone()

    return jsonify({"team": dict(updated)}), 200


@bp.route("/<int:team_id>/disband", methods=["POST"])
@login_required
def disband_team(team_id: int):
    user = get_current_user()
    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            _, err_resp = _lock_team_for_captain(cur, team_id, user["user_id"])
            if err_resp is not None:
                return err_resp

            # FR-010 Precondition: No pending/approved registrations in unfinished, non-cancelled tournaments
            if _has_active_tournament_registration(cur, team_id):
                return (
                    jsonify(
                        {
                            "error": "cannot disband a team with a pending or approved registration in an active tournament"
                        }
                    ),
                    409,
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

            # FR-010 Effect 3: Close all active roster memberships
            cur.execute(
                """
                UPDATE team_memberships
                SET left_at = GREATEST(clock_timestamp(), joined_at + interval '1 microsecond'),
                    leave_reason = 'team_disbanded'
                WHERE team_id = %s AND left_at IS NULL
                """,
                (team_id,),
            )

            # FR-010 Effect 4: Auto-reject all pending join requests for this team
            cur.execute(
                """
                UPDATE join_requests
                SET status = 'rejected', decided_at = now()
                WHERE team_id = %s AND status = 'pending'
                """,
                (team_id,),
            )

    return jsonify({"team": dict(team)}), 200