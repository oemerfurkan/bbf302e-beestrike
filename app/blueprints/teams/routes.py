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