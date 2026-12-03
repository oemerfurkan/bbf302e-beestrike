"""Tournaments and registration.

Owner:  Mehmet Raşit Arda
Tables: tournaments, registrations
Requirements: FR-15 to FR-21, NFR-07 to NFR-09

All queries are raw, parameterized SQL through app.db (no ORM).
"""
from flask import Blueprint, request, jsonify
from queries import create_tournament

bp = Blueprint("tournaments", __name__)

from . import routes  # noqa: E402,F401

@bp.route("/create", methods=["POST"])
def create_tournament_route():
    data = request.get_json()

    tournament_id = create_tournament(
        data["game_id"],
        data["organizer_id"],
        data["name"],
        data.get("description"),
        data["start_date"],
        data["end_date"],
        data["max_teams"],
        data.get("prize_pool", 0)
    )

    return jsonify({
        "message": "Tournament created",
        "tournament_id": tournament_id
    }), 201

# Routes of this blueprint are added here by the owner.
