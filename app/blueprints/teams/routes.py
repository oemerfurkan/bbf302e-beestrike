"""Teams and games HTTP API blueprint (thin layer over app.system.teams).

Owner:  Doğukan Duran
Tables: games, teams, team_memberships, join_requests
Spec:   docs/teams.md (FR-001, FR-002, FR-005 to FR-013; BS-001 to BS-014)
"""
from __future__ import annotations

from typing import Any

from flask import jsonify, request

from app import db
from app.blueprints.users.routes import get_current_user, login_required, role_required
from app.system import teams as teams_system
from app.system.core.errors import (
    AuthenticationError,
    AuthorizationError,
    BusinessRuleError,
    ConflictError,
    DomainError,
    NotFoundError,
    ValidationError,
)

from . import bp


def _domain_error_response(exc: DomainError):
    if isinstance(exc, ValidationError):
        status = 400
    elif isinstance(exc, AuthenticationError):
        status = 401
    elif isinstance(exc, AuthorizationError):
        status = 403
    elif isinstance(exc, NotFoundError):
        status = 404
    elif isinstance(exc, (ConflictError, BusinessRuleError)):
        status = 409
    else:
        status = 400
    return jsonify({"error": str(exc)}), status


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# Games API (FR-001 to FR-004)
# ---------------------------------------------------------------------------


@bp.route("/games", methods=["GET"])
def list_games():
    rows = teams_system.list_games(db.get_db())
    return jsonify({"games": [dict(r) for r in rows]}), 200


@bp.route("/games", methods=["POST"])
@role_required("admin")
def create_game():
    data = request.get_json(silent=True) or {}
    name = data.get("name")
    genre = data.get("genre")
    team_size = data.get("team_size")
    if not isinstance(name, str):
        return jsonify({"error": "name must be a string"}), 400
    if genre is not None and not isinstance(genre, str):
        return jsonify({"error": "genre must be a string"}), 400
    if not _is_strict_int(team_size):
        return jsonify({"error": "team_size must be an integer between 1 and 10"}), 400

    try:
        row = teams_system.create_game(
            db.get_db(), name=name, genre=genre, team_size=team_size
        )
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"game": dict(row)}), 201


@bp.route("/games/<int:game_id>", methods=["PUT"])
@role_required("admin")
def update_game(game_id: int):
    data = request.get_json(silent=True) or {}
    name = data.get("name")
    genre = data.get("genre")
    team_size = data.get("team_size")
    if not isinstance(name, str):
        return jsonify({"error": "name must be a string"}), 400
    if genre is not None and not isinstance(genre, str):
        return jsonify({"error": "genre must be a string"}), 400
    if not _is_strict_int(team_size):
        return jsonify({"error": "team_size must be an integer between 1 and 10"}), 400

    try:
        row = teams_system.update_game(
            db.get_db(), game_id, name=name, genre=genre, team_size=team_size
        )
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"game": dict(row)}), 200


@bp.route("/games/<int:game_id>", methods=["DELETE"])
@role_required("admin")
def delete_game(game_id: int):
    try:
        teams_system.delete_game(db.get_db(), game_id)
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"deleted": True, "game_id": game_id}), 200


# ---------------------------------------------------------------------------
# Teams API (FR-005 to FR-007, Q-04)
# ---------------------------------------------------------------------------


@bp.route("", methods=["GET"])
@bp.route("/", methods=["GET"])
def list_teams():
    search_raw = (request.args.get("q") or "").strip() or None
    game_id_raw = request.args.get("game_id")
    game_id: int | None = None
    if game_id_raw is not None and game_id_raw != "":
        try:
            game_id = int(game_id_raw)
        except ValueError:
            return jsonify({"error": "game_id must be an integer"}), 400

    status_raw = (request.args.get("status") or "").strip().lower() or None
    try:
        rows = teams_system.list_teams(
            db.get_db(), q=search_raw, game_id=game_id, status=status_raw
        )
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"teams": [dict(r) for r in rows]}), 200


@bp.route("", methods=["POST"])
@bp.route("/", methods=["POST"])
@login_required
def create_team():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    game_id = data.get("game_id")
    name = data.get("name")
    tag = data.get("tag")
    if not _is_strict_int(game_id) or game_id <= 0:
        return jsonify({"error": "game_id (positive int) is required"}), 400
    if not isinstance(name, str) or not isinstance(tag, str):
        return jsonify({"error": "name and tag must be strings"}), 400

    try:
        team = teams_system.create_team(
            db.get_db(),
            actor_user_id=user["user_id"],
            game_id=game_id,
            name=name,
            tag=tag,
        )
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"team": dict(team)}), 201


@bp.route("/<int:team_id>", methods=["GET"])
def get_team_detail(team_id: int):
    try:
        team, roster = teams_system.get_team_detail(db.get_db(), team_id)
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"team": dict(team), "roster": [dict(r) for r in roster]}), 200


# ---------------------------------------------------------------------------
# Join requests API (FR-011 to FR-013, Q-05)
# ---------------------------------------------------------------------------


@bp.route("/<int:team_id>/join-requests", methods=["POST"])
@login_required
def send_join_request(team_id: int):
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    message = data.get("message")
    if message is not None and not isinstance(message, str):
        return jsonify({"error": "message must be a string"}), 400

    try:
        row = teams_system.send_join_request(
            db.get_db(),
            team_id=team_id,
            actor_user_id=user["user_id"],
            message=message,
        )
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"join_request": dict(row)}), 201


@bp.route("/<int:team_id>/join-requests", methods=["GET"])
@login_required
def list_team_join_requests(team_id: int):
    user = get_current_user()
    try:
        rows = teams_system.list_team_join_requests(
            db.get_db(), team_id=team_id, actor_user_id=user["user_id"]
        )
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"join_requests": [dict(r) for r in rows]}), 200


@bp.route("/join-requests/<int:request_id>/decide", methods=["POST"])
@login_required
def decide_join_request(request_id: int):
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    decision = data.get("decision")
    if not isinstance(decision, str):
        return jsonify({"error": "decision must be 'accepted' or 'rejected'"}), 400

    try:
        updated = teams_system.decide_join_request(
            db.get_db(),
            request_id=request_id,
            actor_user_id=user["user_id"],
            decision=decision,
        )
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"join_request": dict(updated)}), 200


# ---------------------------------------------------------------------------
# Roster & lifecycle API (FR-008 to FR-010)
# ---------------------------------------------------------------------------


@bp.route("/<int:team_id>/members/<int:member_user_id>/remove", methods=["POST"])
@login_required
def remove_member(team_id: int, member_user_id: int):
    user = get_current_user()
    try:
        row = teams_system.remove_member(
            db.get_db(),
            team_id=team_id,
            actor_user_id=user["user_id"],
            member_user_id=member_user_id,
        )
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"membership": dict(row)}), 200


@bp.route("/<int:team_id>/captain", methods=["PATCH"])
@login_required
def transfer_captain(team_id: int):
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    new_captain_id = data.get("captain_id")
    if not _is_strict_int(new_captain_id) or new_captain_id <= 0:
        return jsonify({"error": "captain_id (positive int) is required"}), 400

    try:
        updated = teams_system.transfer_captain(
            db.get_db(),
            team_id=team_id,
            actor_user_id=user["user_id"],
            new_captain_id=new_captain_id,
        )
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"team": dict(updated)}), 200


@bp.route("/<int:team_id>/disband", methods=["POST"])
@login_required
def disband_team(team_id: int):
    user = get_current_user()
    try:
        team = teams_system.disband_team(
            db.get_db(), team_id=team_id, actor_user_id=user["user_id"]
        )
    except DomainError as exc:
        return _domain_error_response(exc)
    return jsonify({"team": dict(team)}), 200