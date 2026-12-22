"""JSON API routes for tournaments and registrations.

Owner:  Mehmet Raşit Arda
Prefix: /api/tournaments (registered in app/__init__.py)
Core:   app.system.tournaments (Flask-free domain + raw SQL layer)
Spec:   docs/tournaments.md, docs/endpoints.md
"""
from __future__ import annotations

from flask import jsonify, request

from app.blueprints.users.routes import (
    _error_response,
    get_current_user,
    login_required,
    role_required,
)
from app.db import get_db
from app.system import tournaments as tournaments_system
from app.system.core.errors import DomainError

from . import api_bp


# ---------------------------------------------------------------------------
# GET /api/tournaments           — list (public, FR-001)
# GET /api/tournaments/eligible  — eligible for a team (captain, FR-011)
# GET /api/tournaments/<id>      — detail (public, FR-001)
# ---------------------------------------------------------------------------

@api_bp.route("", methods=["GET"])
def list_tournaments():
    game_id = request.args.get("game_id", type=int)
    status = request.args.get("status") or None
    start_date = request.args.get("start_date") or None
    end_date = request.args.get("end_date") or None
    try:
        rows = tournaments_system.list_tournaments(
            get_db(),
            game_id=game_id,
            status=status,
            start_date=start_date,
            end_date=end_date,
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify({"tournaments": [dict(r) for r in rows], "count": len(rows)}), 200


@api_bp.route("/eligible", methods=["GET"])
@login_required
def list_eligible():
    actor = get_current_user()
    team_id = request.args.get("team_id", type=int)
    if team_id is None:
        return jsonify({"error": "team_id query parameter is required"}), 400
    try:
        rows = tournaments_system.list_eligible_tournaments(
            get_db(), team_id, actor["user_id"]
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify({"tournaments": [dict(r) for r in rows]}), 200


@api_bp.route("/<int:tournament_id>", methods=["GET"])
def get_tournament(tournament_id: int):
    try:
        t = tournaments_system.get_tournament(get_db(), tournament_id)
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(t)), 200


# ---------------------------------------------------------------------------
# POST /api/tournaments       — create draft (organizer, FR-002)
# PUT  /api/tournaments/<id>  — update draft (organizer*, FR-003)
# ---------------------------------------------------------------------------

@api_bp.route("", methods=["POST"])
@role_required("organizer")
def create_tournament():
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        t = tournaments_system.create_tournament(
            get_db(),
            actor_user_id=actor["user_id"],
            game_id=data.get("game_id"),
            name=data.get("name", ""),
            description=data.get("description"),
            start_date=data.get("start_date"),
            end_date=data.get("end_date"),
            max_teams=data.get("max_teams"),
            prize_pool=data.get("prize_pool", 0),
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(t)), 201


@api_bp.route("/<int:tournament_id>", methods=["PUT"])
@role_required("organizer")
def update_tournament(tournament_id: int):
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    kwargs = {}
    for field in (
        "game_id",
        "name",
        "description",
        "start_date",
        "end_date",
        "max_teams",
        "prize_pool",
    ):
        if field in data:
            kwargs[field] = data[field]
    try:
        t = tournaments_system.update_tournament(
            get_db(),
            tournament_id,
            actor["user_id"],
            **kwargs,
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(t)), 200


# ---------------------------------------------------------------------------
# Status transitions (FR-004, FR-005)
# POST /api/tournaments/<id>/open
# POST /api/tournaments/<id>/close
# POST /api/tournaments/<id>/start
# POST /api/tournaments/<id>/cancel
# ---------------------------------------------------------------------------

@api_bp.route("/<int:tournament_id>/open", methods=["POST"])
@role_required("organizer")
def open_tournament(tournament_id: int):
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        t = tournaments_system.open_registration(
            get_db(), tournament_id, actor["user_id"], note=data.get("note")
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(t)), 200


@api_bp.route("/<int:tournament_id>/close", methods=["POST"])
@role_required("organizer")
def close_tournament(tournament_id: int):
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        t = tournaments_system.close_registration(
            get_db(), tournament_id, actor["user_id"], note=data.get("note")
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(t)), 200


@api_bp.route("/<int:tournament_id>/start", methods=["POST"])
@role_required("organizer")
def start_tournament(tournament_id: int):
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        t = tournaments_system.start_tournament(
            get_db(), tournament_id, actor["user_id"], note=data.get("note")
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(t)), 200


@api_bp.route("/<int:tournament_id>/cancel", methods=["POST"])
@role_required("organizer")
def cancel_tournament(tournament_id: int):
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        t = tournaments_system.cancel_tournament(
            get_db(), tournament_id, actor["user_id"], note=data.get("note")
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(t)), 200


# ---------------------------------------------------------------------------
# Registrations (FR-006..FR-010)
# GET   /api/tournaments/<id>/registrations             — overview (organizer*)
# POST  /api/tournaments/<id>/registrations             — register team (captain)
# POST  /api/tournaments/registrations/<id>/withdraw    — withdraw (captain)
# POST  /api/tournaments/registrations/<id>/approve     — approve (organizer*)
# POST  /api/tournaments/registrations/<id>/reject      — reject (organizer*)
# PATCH /api/tournaments/registrations/<id>/seed        — set/clear seed (organizer*)
# ---------------------------------------------------------------------------

@api_bp.route("/<int:tournament_id>/registrations", methods=["GET"])
@role_required("organizer")
def list_registrations(tournament_id: int):
    actor = get_current_user()
    try:
        overview = tournaments_system.list_registrations(
            get_db(), tournament_id, actor["user_id"]
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(
        {
            "tournament_id": overview["tournament_id"],
            "max_teams": overview["max_teams"],
            "remaining_slots": overview["remaining_slots"],
            "counts": dict(overview["counts"]),
            "registrations": [dict(r) for r in overview["registrations"]],
        }
    ), 200


@api_bp.route("/<int:tournament_id>/registrations", methods=["POST"])
@login_required
def register_team(tournament_id: int):
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    team_id = data.get("team_id")
    if team_id is None:
        return jsonify({"error": "team_id is required"}), 400
    try:
        reg = tournaments_system.register_team(
            get_db(), tournament_id, team_id, actor["user_id"]
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(reg)), 201


@api_bp.route("/registrations/<int:registration_id>/withdraw", methods=["POST"])
@login_required
def withdraw_registration(registration_id: int):
    actor = get_current_user()
    try:
        reg = tournaments_system.withdraw_registration(
            get_db(), registration_id, actor["user_id"]
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(reg)), 200


@api_bp.route("/registrations/<int:registration_id>/approve", methods=["POST"])
@role_required("organizer")
def approve_registration(registration_id: int):
    actor = get_current_user()
    try:
        reg = tournaments_system.approve_registration(
            get_db(), registration_id, actor["user_id"]
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(reg)), 200


@api_bp.route("/registrations/<int:registration_id>/reject", methods=["POST"])
@role_required("organizer")
def reject_registration(registration_id: int):
    actor = get_current_user()
    try:
        reg = tournaments_system.reject_registration(
            get_db(), registration_id, actor["user_id"]
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(reg)), 200


@api_bp.route("/registrations/<int:registration_id>/seed", methods=["PATCH"])
@role_required("organizer")
def update_seed(registration_id: int):
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    if "seed" not in data:
        return jsonify({"error": "seed field is required (use null to clear)"}), 400
    seed = data["seed"]
    try:
        reg = tournaments_system.update_seed(
            get_db(), registration_id, actor["user_id"], seed
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(reg)), 200
