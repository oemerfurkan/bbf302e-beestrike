"""JSON API routes for statistics, rankings, placements, and history.

Owner:  Emre Erbekin
Prefix: /api/stats (registered in app/__init__.py)
Core:   app.system.stats (Flask-free domain + raw SQL layer)
Spec:   docs/stats.md (FR-001 to FR-007), docs/endpoints.md
"""
from __future__ import annotations

from flask import jsonify, request

from app.blueprints.users.routes import get_current_user, role_required
from app.db import get_db
from app.system import stats as stats_system
from app.system.core.errors import (
    AuthenticationError,
    AuthorizationError,
    BusinessRuleError,
    ConflictError,
    DomainError,
    NotFoundError,
    ValidationError,
)

from . import api_bp


def _error_response(exc: DomainError):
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


def _parse_int_query_param(name: str, *, required: bool = False) -> int | None:
    raw = request.args.get(name)
    if raw is None or raw.strip() == "":
        if required:
            raise ValidationError(f"Query parameter '{name}' (integer) is required.")
        return None
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ValidationError(f"Query parameter '{name}' must be an integer.") from exc


# ---------------------------------------------------------------------------
# FR-001: Finish tournament and freeze placements & prizes
# ---------------------------------------------------------------------------


@api_bp.route("/tournaments/<int:tournament_id>/finish", methods=["POST"])
@role_required("organizer")
def finish_tournament(tournament_id: int):
    actor = get_current_user()
    data = request.get_json(silent=True) or {}
    note = data.get("note")
    if note is not None and not isinstance(note, str):
        return jsonify({"error": "note must be a string"}), 400

    try:
        placements = stats_system.finish_tournament_and_record_placements(
            get_db(),
            tournament_id=tournament_id,
            actor_user_id=actor["user_id"],
            note=note,
        )
    except DomainError as exc:
        return _error_response(exc)

    return jsonify({"tournament_id": tournament_id, "placements": placements}), 200


# ---------------------------------------------------------------------------
# FR-002: Tournament history, final placements, and chronological timeline
# ---------------------------------------------------------------------------


@api_bp.route("/tournaments/history", methods=["GET"])
def tournament_history():
    try:
        game_id = _parse_int_query_param("game_id", required=False)
        status = request.args.get("status")
        if status is not None and status.strip() == "":
            status = None
        rows = stats_system.list_tournament_history(
            get_db(),
            game_id=game_id,
            status=status,
        )
    except DomainError as exc:
        return _error_response(exc)

    return jsonify({"tournaments": [dict(row) for row in rows]}), 200


@api_bp.route("/tournaments/<int:tournament_id>/placements", methods=["GET"])
def tournament_placements(tournament_id: int):
    try:
        rows = stats_system.get_tournament_placements(get_db(), tournament_id)
    except DomainError as exc:
        return _error_response(exc)

    return jsonify({"tournament_id": tournament_id, "placements": [dict(row) for row in rows]}), 200


@api_bp.route("/tournaments/<int:tournament_id>/history", methods=["GET"])
def tournament_status_timeline(tournament_id: int):
    try:
        rows = stats_system.get_tournament_status_history(get_db(), tournament_id)
    except DomainError as exc:
        return _error_response(exc)

    return jsonify({"tournament_id": tournament_id, "history": [dict(row) for row in rows]}), 200


# ---------------------------------------------------------------------------
# FR-003: Team rankings per game
# ---------------------------------------------------------------------------


@api_bp.route("/games/<int:game_id>/rankings", methods=["GET"])
def game_team_rankings(game_id: int):
    try:
        rows = stats_system.get_team_rankings(get_db(), game_id)
    except DomainError as exc:
        return _error_response(exc)

    return jsonify({"game_id": game_id, "rankings": [dict(row) for row in rows]}), 200


# ---------------------------------------------------------------------------
# FR-004: Team statistics & placement history
# ---------------------------------------------------------------------------


@api_bp.route("/teams/<int:team_id>", methods=["GET"])
def team_statistics(team_id: int):
    conn = get_db()
    try:
        summary = stats_system.get_team_stats(conn, team_id)
        placements = stats_system.get_team_placement_history(conn, team_id)
    except DomainError as exc:
        return _error_response(exc)

    return (
        jsonify(
            {
                "stats": dict(summary),
                "placements": [dict(row) for row in placements],
            }
        ),
        200,
    )


# ---------------------------------------------------------------------------
# FR-005: Player career statistics & tournament history
# ---------------------------------------------------------------------------


@api_bp.route("/players/<int:user_id>", methods=["GET"])
def player_statistics(user_id: int):
    conn = get_db()
    try:
        summary = stats_system.get_player_stats(conn, user_id)
        tournaments = stats_system.get_player_tournament_history(conn, user_id)
    except DomainError as exc:
        return _error_response(exc)

    return (
        jsonify(
            {
                "stats": dict(summary),
                "tournaments": [dict(row) for row in tournaments],
            }
        ),
        200,
    )


# ---------------------------------------------------------------------------
# FR-006: Head-to-head records between two teams
# ---------------------------------------------------------------------------


@api_bp.route("/head-to-head", methods=["GET"])
def head_to_head():
    try:
        team1_id = _parse_int_query_param("team1_id", required=True)
        team2_id = _parse_int_query_param("team2_id", required=True)
        result = stats_system.get_head_to_head(get_db(), team1_id, team2_id)
    except DomainError as exc:
        return _error_response(exc)

    return jsonify({"head_to_head": result}), 200


# ---------------------------------------------------------------------------
# FR-007: Admin & Organizer dashboard
# ---------------------------------------------------------------------------


@api_bp.route("/dashboard", methods=["GET"])
@role_required("admin", "organizer")
def dashboard():
    try:
        rows = stats_system.get_dashboard_summary(get_db())
    except DomainError as exc:
        return _error_response(exc)

    return jsonify({"games": [dict(row) for row in rows]}), 200
