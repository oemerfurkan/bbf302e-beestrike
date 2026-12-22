"""JSON API routes for matches, brackets, and result reports.

Owner:  Muhammet Ahmet Saydam
Prefix: /api/matches (registered in app/__init__.py)
Core:   app.system.matches (Flask-free domain + raw SQL layer)
Spec:   docs/matches.md, docs/endpoints.md
"""

from __future__ import annotations

from flask import jsonify, request

from app.blueprints.users.routes import (
    _error_response,
    get_current_user,
    get_json_object,
    login_required,
    role_required,
)
from app.db import get_db
from app.system import matches as matches_system
from app.system.core.errors import DomainError

from . import api_bp

# ---------------------------------------------------------------------------
# Public read endpoints
# ---------------------------------------------------------------------------


@api_bp.route("/tournaments/<int:tournament_id>", methods=["GET"])
def bracket(tournament_id: int):
    """GET /api/matches/tournaments/<id>  — bracket view + best_of."""
    try:
        rows = matches_system.get_bracket(get_db(), tournament_id)
    except DomainError as exc:
        return _error_response(exc)
    return jsonify([dict(r) for r in rows]), 200


@api_bp.route("/upcoming", methods=["GET"])
def upcoming():
    """GET /api/matches/upcoming  — upcoming matches, optionally filtered."""
    tournament_id = request.args.get("tournament_id", type=int)
    try:
        rows = matches_system.get_upcoming_matches(
            get_db(), tournament_id=tournament_id
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify([dict(r) for r in rows]), 200


@api_bp.route("/tournaments/<int:tournament_id>/path/<int:team_id>", methods=["GET"])
def team_path(tournament_id: int, team_id: int):
    """GET /api/matches/tournaments/<id>/path/<team_id>  — team's bracket path."""
    try:
        rows = matches_system.get_team_path(get_db(), tournament_id, team_id)
    except DomainError as exc:
        return _error_response(exc)
    return jsonify([dict(r) for r in rows]), 200


# ---------------------------------------------------------------------------
# Bracket generation
# POST /api/matches/tournaments/<id>/generate  —  organizer*
# ---------------------------------------------------------------------------


@api_bp.route("/tournaments/<int:tournament_id>/generate", methods=["POST"])
@role_required("organizer")
def generate_bracket(tournament_id: int):
    actor = get_current_user()
    try:
        data = get_json_object()
        best_of = data.get("best_of", 1)
        result = matches_system.generate_bracket(
            get_db(), tournament_id, actor["user_id"], best_of=best_of
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(result), 201


# ---------------------------------------------------------------------------
# Match management
# PATCH /api/matches/<id>/schedule  —  organizer*
# PATCH /api/matches/<id>/format    —  organizer*
# PATCH /api/matches/<id>/result    —  organizer*
# ---------------------------------------------------------------------------


@api_bp.route("/<int:match_id>/schedule", methods=["PATCH"])
@role_required("organizer")
def schedule_match(match_id: int):
    actor = get_current_user()
    try:
        data = get_json_object()
        scheduled_at = data.get("scheduled_at")
        if not scheduled_at:
            return jsonify({"error": "scheduled_at is required"}), 400
        row = matches_system.schedule_match(
            get_db(), match_id, actor["user_id"], scheduled_at
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(row)), 200


@api_bp.route("/<int:match_id>/format", methods=["PATCH"])
@role_required("organizer")
def set_match_format(match_id: int):
    actor = get_current_user()
    try:
        data = get_json_object()
        best_of = data.get("best_of")
        if best_of is None:
            return jsonify({"error": "best_of is required"}), 400
        result = matches_system.set_round_format(
            get_db(), match_id, actor["user_id"], best_of
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(result), 200


@api_bp.route("/<int:match_id>/result", methods=["PATCH"])
@role_required("organizer")
def enter_result(match_id: int):
    actor = get_current_user()
    try:
        data = get_json_object()
        team1_score = data.get("team1_score")
        team2_score = data.get("team2_score")
        winner_team_id = data.get("winner_team_id")
        if None in (team1_score, team2_score, winner_team_id):
            return jsonify(
                {"error": "team1_score, team2_score and winner_team_id are required"}
            ), 400
        result = matches_system.enter_result(
            get_db(),
            match_id,
            actor["user_id"],
            team1_score=team1_score,
            team2_score=team2_score,
            winner_team_id=winner_team_id,
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(result), 200


# ---------------------------------------------------------------------------
# Reports
# POST /api/matches/<id>/reports  —  captain
# GET  /api/matches/<id>/reports  —  organizer*
# GET  /api/matches/needs-review  —  organizer
# POST /api/matches/reports/<id>/confirm  —  organizer*
# POST /api/matches/reports/<id>/reject   —  organizer*
# ---------------------------------------------------------------------------


@api_bp.route("/<int:match_id>/reports", methods=["POST"])
@login_required
def submit_report(match_id: int):
    actor = get_current_user()
    try:
        data = get_json_object()
        reporting_team_id = data.get("reporting_team_id")
        team1_score = data.get("team1_score")
        team2_score = data.get("team2_score")
        winner_team_id = data.get("winner_team_id")
        if None in (reporting_team_id, team1_score, team2_score, winner_team_id):
            return jsonify(
                {
                    "error": "reporting_team_id, team1_score, team2_score and winner_team_id are required"
                }
            ), 400
        report = matches_system.submit_report(
            get_db(),
            match_id,
            actor["user_id"],
            reporting_team_id=reporting_team_id,
            team1_score=team1_score,
            team2_score=team2_score,
            winner_team_id=winner_team_id,
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(report)), 201


@api_bp.route("/<int:match_id>/reports", methods=["GET"])
@role_required("organizer")
def list_reports(match_id: int):
    actor = get_current_user()
    try:
        rows = matches_system.list_reports(get_db(), match_id, actor["user_id"])
    except DomainError as exc:
        return _error_response(exc)
    return jsonify([dict(r) for r in rows]), 200


@api_bp.route("/needs-review", methods=["GET"])
@role_required("organizer")
def needs_review():
    actor = get_current_user()
    tournament_id = request.args.get("tournament_id", type=int)
    try:
        rows = matches_system.get_matches_needing_review(
            get_db(), actor["user_id"], tournament_id=tournament_id
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify([dict(r) for r in rows]), 200


@api_bp.route("/reports/<int:report_id>/confirm", methods=["POST"])
@role_required("organizer")
def confirm_report(report_id: int):
    actor = get_current_user()
    try:
        result = matches_system.confirm_report(get_db(), report_id, actor["user_id"])
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(result), 200


@api_bp.route("/reports/<int:report_id>/reject", methods=["POST"])
@role_required("organizer")
def reject_report(report_id: int):
    actor = get_current_user()
    try:
        result = matches_system.reject_report(get_db(), report_id, actor["user_id"])
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(dict(result)), 200
