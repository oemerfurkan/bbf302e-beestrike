"""Tournaments and registration.

Owner:  Mehmet Raşit Arda
Tables: tournaments, registrations
Requirements: FR-15 to FR-21, NFR-07 to NFR-09

All queries are raw, parameterized SQL through app.db (no ORM).
"""
"""Tournaments and registration.

Owner:  Mehmet Raşit Arda
Tables: tournaments, registrations
Requirements: FR-15 to FR-21, NFR-07 to NFR-09

All queries are raw, parameterised SQL through app.db (no ORM).
"""
from flask import jsonify, request

from . import bp
from .queries import cancel_tournament, create_tournament, update_tournament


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
        data.get("prize_pool", 0),
    )
    return jsonify({"message": "Tournament created", "tournament_id": tournament_id}), 201


@bp.route("/<int:tournament_id>", methods=["PUT"])
def update_tournament_route(tournament_id):
    data = request.get_json()
    tid = update_tournament(
        tournament_id,
        data["game_id"],
        data["name"],
        data.get("description"),
        data["start_date"],
        data["end_date"],
        data["max_teams"],
        data.get("prize_pool", 0),
    )
    if tid is None:
        return jsonify({"error": "tournament not found"}), 404
    return jsonify({"message": "Tournament updated", "tournament_id": tid})


@bp.route("/<int:tournament_id>/cancel", methods=["POST"])
def cancel_tournament_route(tournament_id):
    tid = cancel_tournament(tournament_id)
    if tid is None:
        return jsonify({"error": "tournament not found or already finished/cancelled"}), 404
    return jsonify({"message": "Tournament cancelled", "tournament_id": tid})
