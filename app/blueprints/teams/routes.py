"""Teams and games routes.

Owner:  Doğukan Duran
Tables: games, teams, team_memberships, join_requests
Requirements: FR-08 to FR-14, NFR-04 to NFR-06
Complex Queries: Q-04, Q-05

All queries are raw, parameterized SQL through app.db (no ORM).
"""
from __future__ import annotations

import psycopg
from flask import jsonify, request

from app import db
from app.blueprints.users.routes import get_current_user, login_required, role_required

from . import bp


def _is_team_captain(cur, team_id: int, user_id: int) -> bool:
    cur.execute(
        "SELECT 1 FROM teams WHERE team_id = %s AND captain_id = %s AND status = 'active'",
        (team_id, user_id),
    )
    return cur.fetchone() is not None


# ---------------------------------------------------------------------------
# FR-08: Game catalog (list & admin create)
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
    name = (data.get("name") or "").strip()
    genre = (data.get("genre") or "").strip() or None
    team_size = data.get("team_size")

    if not name or not isinstance(team_size, int):
        return jsonify({"error": "name and integer team_size are required"}), 400

    try:
        row = db.query_one(
            """
            INSERT INTO games (name, genre, team_size)
            VALUES (%s, %s, %s)
            RETURNING game_id, name, genre, team_size, created_at
            """,
            (name, genre, team_size),
        )
    except psycopg.Error as exc:
        return jsonify({"error": str(exc.diag.message_primary or exc)}), 409

    return jsonify({"game": dict(row)}), 201



# ---------------------------------------------------------------------------
# FR-09, FR-10, Q-04: Team search (with roster fill) & team creation
# ---------------------------------------------------------------------------


@bp.route("", methods=["GET"])
@bp.route("/", methods=["GET"])
def list_teams():
    search = (request.args.get("q") or "").strip()
    game_id = request.args.get("game_id", type=int)

    conditions = ["t.status = 'active'"]
    params: list[object] = []

    if search:
        conditions.append("(t.name ILIKE %s OR t.tag ILIKE %s)")
        like_term = f"%{search}%"
        params.extend([like_term, like_term])

    if game_id is not None:
        conditions.append("t.game_id = %s")
        params.append(game_id)

    where_sql = " AND ".join(conditions)

    # Complex Query Q-04: Team search with active roster fill count
    sql = f"""
        SELECT
            t.team_id,
            t.name AS team_name,
            t.tag,
            g.game_id,
            g.name AS game_name,
            pp.gamertag AS captain_gamertag,
            COUNT(tm.membership_id) AS current_roster_size,
            g.team_size AS max_roster_size,
            t.status,
            t.created_at
        FROM teams t
        JOIN games g ON t.game_id = g.game_id
        JOIN users u ON t.captain_id = u.user_id
        LEFT JOIN player_profiles pp ON u.user_id = pp.user_id
        LEFT JOIN team_memberships tm ON t.team_id = tm.team_id AND tm.left_at IS NULL
        WHERE {where_sql}
        GROUP BY t.team_id, t.name, t.tag, g.game_id, g.name, pp.gamertag, g.team_size, t.status, t.created_at
        ORDER BY t.created_at DESC
    """
    rows = db.query_all(sql, tuple(params))
    return jsonify({"teams": [dict(r) for r in rows]}), 200


@bp.route("", methods=["POST"])
@bp.route("/", methods=["POST"])
@login_required
def create_team():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    game_id = data.get("game_id")
    name = (data.get("name") or "").strip()
    tag = (data.get("tag") or "").strip()

    if not isinstance(game_id, int) or not name or not tag:
        return jsonify({"error": "game_id (int), name, and tag are required"}), 400

    conn = db.get_db()
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                # NFR-05: One active team per player per game
                cur.execute(
                    """
                    SELECT 1
                    FROM team_memberships tm
                    JOIN teams t ON tm.team_id = t.team_id
                    WHERE tm.user_id = %s AND tm.left_at IS NULL AND t.game_id = %s
                    FOR UPDATE
                    """,
                    (user["user_id"], game_id),
                )
                if cur.fetchone():
                    return jsonify({"error": "player already belongs to an active team in this game"}), 409

                # Atomic CTE: create team + insert captain into active roster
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
    except psycopg.Error as exc:
        return jsonify({"error": str(exc.diag.message_primary or exc)}), 409

    return jsonify({"team": dict(team)}), 201


@bp.route("/<int:team_id>", methods=["GET"])
def get_team_detail(team_id: int):
    team = db.query_one(
        """
        SELECT t.team_id, t.name, t.tag, t.status, t.captain_id, t.created_at, t.disbanded_at,
               g.game_id, g.name AS game_name, g.team_size AS max_roster_size
        FROM teams t
        JOIN games g ON t.game_id = g.game_id
        WHERE t.team_id = %s
        """,
        (team_id,),
    )
    if team is None:
        return jsonify({"error": "team not found"}), 404

    roster = db.query_all(
        """
        SELECT tm.membership_id, tm.user_id, u.username, pp.gamertag, tm.joined_at, tm.left_at, tm.leave_reason
        FROM team_memberships tm
        JOIN users u ON tm.user_id = u.user_id
        LEFT JOIN player_profiles pp ON u.user_id = pp.user_id
        WHERE tm.team_id = %s
        ORDER BY (tm.left_at IS NULL) DESC, tm.joined_at ASC
        """,
        (team_id,),
    )
    return jsonify({"team": dict(team), "roster": [dict(r) for r in roster]}), 200



# ---------------------------------------------------------------------------
# FR-14, Q-05: Join requests (submit, captain queue with can_accept, decide)
# ---------------------------------------------------------------------------


@bp.route("/<int:team_id>/join-requests", methods=["POST"])
@login_required
def send_join_request(team_id: int):
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip() or None

    try:
        row = db.query_one(
            """
            INSERT INTO join_requests (team_id, user_id, message)
            VALUES (%s, %s, %s)
            RETURNING request_id, team_id, user_id, message, status, created_at
            """,
            (team_id, user["user_id"], message),
        )
    except psycopg.Error as exc:
        return jsonify({"error": str(exc.diag.message_primary or exc)}), 409

    return jsonify({"join_request": dict(row)}), 201


@bp.route("/<int:team_id>/join-requests", methods=["GET"])
@login_required
def list_team_join_requests(team_id: int):
    user = get_current_user()
    conn = db.get_db()
    with conn.cursor() as cur:
        if not _is_team_captain(cur, team_id, user["user_id"]):
            return jsonify({"error": "only the active team captain can view join requests"}), 403

        # Complex Query Q-05: Pending join requests with live acceptability flag
        cur.execute(
            """
            SELECT
                jr.request_id,
                jr.user_id AS requester_id,
                pp.gamertag AS requester_gamertag,
                jr.message,
                jr.created_at,
                (
                    (SELECT COUNT(*) FROM team_memberships tm WHERE tm.team_id = t.team_id AND tm.left_at IS NULL) < g.team_size
                    AND NOT EXISTS (
                        SELECT 1
                        FROM team_memberships tm2
                        JOIN teams t2 ON tm2.team_id = t2.team_id
                        WHERE tm2.user_id = jr.user_id
                          AND tm2.left_at IS NULL
                          AND t2.game_id = t.game_id
                    )
                ) AS can_accept
            FROM join_requests jr
            JOIN teams t ON jr.team_id = t.team_id
            JOIN games g ON t.game_id = g.game_id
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
    decision = (data.get("decision") or "").strip().lower()
    if decision not in ("accepted", "rejected"):
        return jsonify({"error": "decision must be 'accepted' or 'rejected'"}), 400

    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT jr.request_id, jr.team_id, jr.user_id, jr.status, t.captain_id, t.game_id, g.team_size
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
            if req_row["status"] != "pending":
                return jsonify({"error": "join request already decided"}), 409

            if decision == "accepted":
                cur.execute(
                    "SELECT COUNT(*) AS cnt FROM team_memberships WHERE team_id = %s AND left_at IS NULL",
                    (req_row["team_id"],),
                )
                if cur.fetchone()["cnt"] >= req_row["team_size"]:
                    return jsonify({"error": "team roster is already full"}), 409

                cur.execute(
                    """
                    SELECT 1 FROM team_memberships tm
                    JOIN teams t2 ON tm.team_id = t2.team_id
                    WHERE tm.user_id = %s AND tm.left_at IS NULL AND t2.game_id = %s
                    """,
                    (req_row["user_id"], req_row["game_id"]),
                )
                if cur.fetchone():
                    return jsonify({"error": "player is already on an active team for this game"}), 409

                cur.execute(
                    "INSERT INTO team_memberships (team_id, user_id) VALUES (%s, %s)",
                    (req_row["team_id"], req_row["user_id"]),
                )

            cur.execute(
                """
                UPDATE join_requests
                SET status = %s, decided_by = %s, decided_at = now()
                WHERE request_id = %s
                RETURNING request_id, status, decided_by, decided_at
                """,
                (decision, user["user_id"], request_id),
            )
            updated = cur.fetchone()

    return jsonify({"join_request": dict(updated)}), 200


# ---------------------------------------------------------------------------
# FR-11, FR-12, FR-13: Remove member, transfer captaincy, disband team
# ---------------------------------------------------------------------------


@bp.route("/<int:team_id>/members/<int:member_user_id>/remove", methods=["POST"])
@login_required
def remove_member(team_id: int, member_user_id: int):
    user = get_current_user()
    if member_user_id == user["user_id"]:
        return jsonify({"error": "captain cannot remove self; transfer captaincy or disband"}), 400

    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            if not _is_team_captain(cur, team_id, user["user_id"]):
                return jsonify({"error": "forbidden"}), 403

            cur.execute(
                """
                UPDATE team_memberships
                SET left_at = now(), leave_reason = 'removed'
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
    if not isinstance(new_captain_id, int):
        return jsonify({"error": "captain_id (int) is required"}), 400

    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            if not _is_team_captain(cur, team_id, user["user_id"]):
                return jsonify({"error": "forbidden"}), 403

            cur.execute(
                "SELECT 1 FROM team_memberships WHERE team_id = %s AND user_id = %s AND left_at IS NULL",
                (team_id, new_captain_id),
            )
            if cur.fetchone() is None:
                return jsonify({"error": "new captain must be an active team member"}), 409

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
            if not _is_team_captain(cur, team_id, user["user_id"]):
                return jsonify({"error": "forbidden"}), 403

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
                SET left_at = now(), leave_reason = 'team_disbanded'
                WHERE team_id = %s AND left_at IS NULL
                """,
                (team_id,),
            )

    return jsonify({"team": dict(team)}), 200