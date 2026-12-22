"""Jinja2 HTML views for statistics, rankings, placements, history, and dashboard.

Owner:  Emre Erbekin
Prefix: /stats (registered in app/__init__.py)
Core:   app.system.stats (Flask-free domain + raw SQL layer)
Spec:   docs/stats.md (FR-001 to FR-007), docs/endpoints.md
"""
from __future__ import annotations

from flask import flash, redirect, render_template, request, url_for

from app.blueprints.users.routes import get_current_user
from app.db import get_db
from app.system import stats as stats_system
from app.system import teams as teams_system
from app.system import tournaments as tournaments_system
from app.system import users as users_system
from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    DomainError,
    NotFoundError,
    ValidationError,
)

from . import views_bp


def _parse_optional_int(raw: str | None) -> tuple[int | None, str | None]:
    if raw is None or raw.strip() == "":
        return None, None
    try:
        return int(raw.strip()), None
    except ValueError:
        return None, f"Invalid integer value: '{raw}'."


def _render_error(status_code: int, title: str, message: str):
    return (
        render_template(
            "error.html",
            status_code=status_code,
            error_title=title,
            error_message=message,
        ),
        status_code,
    )


# ---------------------------------------------------------------------------
# FR-003 (Q-10): Team rankings per game
# ---------------------------------------------------------------------------


@views_bp.route("/rankings", methods=["GET"])
def rankings_page():
    conn = get_db()
    games = teams_system.list_games(conn)
    selected_game_id, parse_err = _parse_optional_int(request.args.get("game_id"))
    error = parse_err
    selected_game = None
    rankings = []

    if error is None:
        if selected_game_id is None and games:
            selected_game_id = games[0]["game_id"]

        if selected_game_id is not None:
            selected_game = next(
                (g for g in games if g["game_id"] == selected_game_id),
                None,
            )
            try:
                rankings = stats_system.get_team_rankings(conn, selected_game_id)
            except NotFoundError as exc:
                return _render_error(404, "Game Not Found", str(exc))

    return render_template(
        "stats/rankings.html",
        games=games,
        selected_game_id=selected_game_id,
        selected_game=selected_game,
        rankings=rankings,
        error=error,
    )


# ---------------------------------------------------------------------------
# FR-002: Past tournament history (finished & cancelled)
# ---------------------------------------------------------------------------


@views_bp.route("/history", methods=["GET"])
def history_page():
    conn = get_db()
    games = teams_system.list_games(conn)
    game_id, parse_err = _parse_optional_int(request.args.get("game_id"))
    status = (request.args.get("status") or "").strip() or None
    error = parse_err
    tournaments = []

    if error is None:
        try:
            tournaments = stats_system.list_tournament_history(
                conn,
                game_id=game_id,
                status=status,
            )
        except ValidationError as exc:
            error = str(exc)

    return render_template(
        "stats/history.html",
        games=games,
        selected_game_id=game_id,
        selected_status=status or "",
        tournaments=tournaments,
        error=error,
    )


# ---------------------------------------------------------------------------
# FR-001 & FR-002: Tournament placements, status timeline, and Finish form
# ---------------------------------------------------------------------------


@views_bp.route("/tournaments/<int:tournament_id>", methods=["GET"])
def tournament_results_page(tournament_id: int):
    conn = get_db()
    try:
        tournament = tournaments_system.get_tournament(conn, tournament_id)
    except NotFoundError as exc:
        return _render_error(404, "Tournament Not Found", str(exc))

    placements = stats_system.get_tournament_placements(conn, tournament_id)
    timeline = stats_system.get_tournament_status_history(conn, tournament_id)
    user = get_current_user()
    can_finish = (
        user is not None
        and "organizer" in user["roles"]
        and tournament["organizer_id"] == user["user_id"]
        and tournament["status"] == "ongoing"
    )

    return render_template(
        "stats/tournament_results.html",
        tournament=tournament,
        placements=placements,
        timeline=timeline,
        can_finish=can_finish,
    )


@views_bp.route("/tournaments/<int:tournament_id>/finish", methods=["POST"])
def finish_tournament_form(tournament_id: int):
    user = get_current_user()
    if user is None:
        return _render_error(
            401,
            "Authentication Required",
            "Please sign in as the assigned organizer to finish this tournament.",
        )
    if "organizer" not in user["roles"]:
        return _render_error(
            403,
            "Access Denied",
            "Only users with the 'organizer' role can finish tournaments.",
        )

    note = (request.form.get("note") or "").strip() or None
    try:
        recorded = stats_system.finish_tournament_and_record_placements(
            get_db(),
            tournament_id=tournament_id,
            actor_user_id=user["user_id"],
            note=note,
        )
    except NotFoundError as exc:
        return _render_error(404, "Tournament Not Found", str(exc))
    except AuthorizationError as exc:
        return _render_error(403, "Access Denied", str(exc))
    except (ValidationError, BusinessRuleError, DomainError) as exc:
        flash(str(exc), "error")
        return redirect(
            url_for("stats.tournament_results_page", tournament_id=tournament_id)
        )

    flash(
        f"Tournament finished! {len(recorded)} team placements and prizes have been frozen.",
        "success",
    )
    return redirect(
        url_for("stats.tournament_results_page", tournament_id=tournament_id)
    )


# ---------------------------------------------------------------------------
# FR-004: Team statistics & placement history
# ---------------------------------------------------------------------------


@views_bp.route("/teams/<int:team_id>", methods=["GET"])
def team_stats_page(team_id: int):
    conn = get_db()
    try:
        summary = stats_system.get_team_stats(conn, team_id)
        placements = stats_system.get_team_placement_history(conn, team_id)
    except NotFoundError as exc:
        return _render_error(404, "Team Not Found", str(exc))

    return render_template(
        "stats/team_stats.html",
        stats=summary,
        placements=placements,
    )


# ---------------------------------------------------------------------------
# FR-005 (Q-11): Player directory, career statistics & tournament history
# ---------------------------------------------------------------------------


@views_bp.route("/players", methods=["GET"])
def players_directory_page():
    conn = get_db()
    players = users_system.list_players_directory(conn)
    return render_template("stats/players_directory.html", players=players)


@views_bp.route("/players/<int:user_id>", methods=["GET"])
def player_stats_page(user_id: int):
    conn = get_db()
    try:
        summary = stats_system.get_player_stats(conn, user_id)
        tournaments = stats_system.get_player_tournament_history(conn, user_id)
    except NotFoundError as exc:
        return _render_error(404, "Player Not Found", str(exc))

    return render_template(
        "stats/player_stats.html",
        stats=summary,
        tournaments=tournaments,
    )


# ---------------------------------------------------------------------------
# FR-006 (Q-12): Head-to-head comparison between two teams
# ---------------------------------------------------------------------------


@views_bp.route("/head-to-head", methods=["GET"])
def head_to_head_page():
    conn = get_db()
    teams = sorted(
        teams_system.list_teams(conn),
        key=lambda r: (r["game_name"].lower(), r["status"], r["team_name"].lower()),
    )
    team1_id, err1 = _parse_optional_int(request.args.get("team1_id"))
    team2_id, err2 = _parse_optional_int(request.args.get("team2_id"))
    error = err1 or err2
    result = None

    if error is None and (team1_id is not None or team2_id is not None):
        if team1_id is None or team2_id is None:
            error = "Please select both Team 1 and Team 2 to compare."
        else:
            try:
                result = stats_system.get_head_to_head(conn, team1_id, team2_id)
            except (ValidationError, NotFoundError) as exc:
                error = str(exc)

    return render_template(
        "stats/head_to_head.html",
        teams=teams,
        selected_team1_id=team1_id,
        selected_team2_id=team2_id,
        result=result,
        error=error,
    )


# ---------------------------------------------------------------------------
# FR-007 (Q-13): Protected Admin & Organizer dashboard
# ---------------------------------------------------------------------------


@views_bp.route("/dashboard", methods=["GET"])
def dashboard_page():
    user = get_current_user()
    if user is None:
        return _render_error(
            401,
            "Authentication Required",
            "The platform dashboard is restricted to signed-in organizers and administrators.",
        )
    if not any(role in user["roles"] for role in ("admin", "organizer")):
        return _render_error(
            403,
            "Access Denied",
            "You need the 'organizer' or 'admin' role to view the platform dashboard.",
        )

    conn = get_db()
    games = stats_system.get_dashboard_summary(conn)
    totals = {
        "games": len(games),
        "active_teams": sum(int(g["active_teams"]) for g in games),
        "total_tournaments": sum(int(g["total_tournaments"]) for g in games),
        "ongoing_tournaments": sum(int(g["ongoing_tournaments"]) for g in games),
        "finished_tournaments": sum(int(g["finished_tournaments"]) for g in games),
    }

    ongoing_scope = (
        None if "admin" in user["roles"] else user["user_id"]
    )
    ongoing_tournaments = stats_system.list_ongoing_tournaments(
        conn, organizer_id=ongoing_scope
    )

    return render_template(
        "stats/dashboard.html",
        games=games,
        totals=totals,
        ongoing_tournaments=ongoing_tournaments,
    )
