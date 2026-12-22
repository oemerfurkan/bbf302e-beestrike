"""HTML views for tournaments, lifecycle management, registrations, and seeding.

Owner:  Mehmet Raşit Arda
Prefix: /tournaments (registered in app/__init__.py)
Core:   app.system.tournaments (Flask-free domain + raw SQL layer)
Spec:   docs/tournaments.md (FR-001..FR-011), docs/endpoints.md §4
"""

from __future__ import annotations

from flask import flash, redirect, render_template, request, url_for

from app.blueprints.users.routes import get_current_user, login_required, role_required
from app.db import get_db
from app.system import matches as matches_system
from app.system import teams as teams_system
from app.system import tournaments as tournaments_system
from app.system.core.errors import AuthorizationError, DomainError, NotFoundError

from . import views_bp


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


def _redirect_tournament(tournament_id: int | None):
    if tournament_id:
        return redirect(url_for("tournaments.detail", tournament_id=tournament_id))
    return redirect(url_for("tournaments.index"))


# ---------------------------------------------------------------------------
# FR-001 & FR-002: Tournament directory & create form
# ---------------------------------------------------------------------------


@views_bp.route("", methods=["GET"])
@views_bp.route("/", methods=["GET"])
def index():
    conn = get_db()
    games = teams_system.list_games(conn)

    game_id_raw = (request.args.get("game_id") or "").strip()
    game_id = int(game_id_raw) if game_id_raw.isdigit() else None
    status = (request.args.get("status") or "").strip() or None
    start_date = (request.args.get("start_date") or "").strip() or None
    end_date = (request.args.get("end_date") or "").strip() or None

    error = None
    tournaments = []
    try:
        tournaments = tournaments_system.list_tournaments(
            conn,
            game_id=game_id,
            status=status,
            start_date=start_date,
            end_date=end_date,
        )
    except DomainError as exc:
        error = str(exc)

    user = get_current_user()
    is_organizer = bool(user and "organizer" in user["roles"])

    return render_template(
        "tournaments/index.html",
        tournaments=tournaments,
        games=games,
        selected_game_id=game_id,
        selected_status=status or "",
        start_date=start_date or "",
        end_date=end_date or "",
        is_organizer=is_organizer,
        error=error,
    )


@views_bp.route("/create", methods=["POST"])
@role_required("organizer")
def create():
    user = get_current_user()
    try:
        tr = tournaments_system.create_tournament(
            get_db(),
            actor_user_id=user["user_id"],
            game_id=request.form.get("game_id"),
            name=request.form.get("name", ""),
            description=request.form.get("description"),
            start_date=request.form.get("start_date", ""),
            end_date=request.form.get("end_date", ""),
            max_teams=request.form.get("max_teams"),
            prize_pool=request.form.get("prize_pool") or "0",
        )
    except DomainError as exc:
        flash(str(exc), "error")
        return redirect(url_for("tournaments.index"))

    flash(f"Tournament '{tr['name']}' created as draft.", "success")
    return redirect(url_for("tournaments.detail", tournament_id=tr["tournament_id"]))


# ---------------------------------------------------------------------------
# FR-011: Eligible open tournaments for captain's team
# ---------------------------------------------------------------------------


@views_bp.route("/eligible", methods=["GET"])
@login_required
def eligible():
    conn = get_db()
    user = get_current_user()

    all_active = teams_system.list_teams(conn, status="active")
    captained_teams = [t for t in all_active if t["captain_id"] == user["user_id"]]

    team_id_raw = (request.args.get("team_id") or "").strip()
    selected_team_id = int(team_id_raw) if team_id_raw.isdigit() else None
    if selected_team_id is None and captained_teams:
        selected_team_id = captained_teams[0]["team_id"]

    selected_team = next(
        (t for t in captained_teams if t["team_id"] == selected_team_id), None
    )
    tournaments = []
    error = None

    if selected_team_id is not None:
        try:
            tournaments = tournaments_system.list_eligible_tournaments(
                conn, selected_team_id, user["user_id"]
            )
        except AuthorizationError as exc:
            return _render_error(403, "Access Denied", str(exc))
        except NotFoundError as exc:
            return _render_error(404, "Team Not Found", str(exc))
        except DomainError as exc:
            error = str(exc)

    return render_template(
        "tournaments/eligible.html",
        captained_teams=captained_teams,
        selected_team=selected_team,
        selected_team_id=selected_team_id,
        tournaments=tournaments,
        error=error,
    )


# ---------------------------------------------------------------------------
# FR-001, FR-003..FR-010: Unified Event Hub & Management Actions
# ---------------------------------------------------------------------------


@views_bp.route("/<int:tournament_id>", methods=["GET"])
def detail(tournament_id: int):
    conn = get_db()
    try:
        tournament = tournaments_system.get_tournament(conn, tournament_id)
    except NotFoundError as exc:
        return _render_error(404, "Tournament Not Found", str(exc))

    user = get_current_user()
    is_assigned_organizer = bool(
        user
        and "organizer" in user["roles"]
        and tournament["organizer_id"] == user["user_id"]
    )

    games = (
        teams_system.list_games(conn)
        if (is_assigned_organizer and tournament["status"] == "draft")
        else []
    )

    overview = None
    if is_assigned_organizer:
        overview = tournaments_system.list_registrations(
            conn, tournament_id, user["user_id"]
        )

    bracket_matches = matches_system.get_bracket(conn, tournament_id)
    bracket_exists = len(bracket_matches) > 0

    # Captain context: check if signed-in user captains an active team for this game
    captain_team = None
    captain_registration = None
    if user is not None:
        game_teams = teams_system.list_teams(
            conn, game_id=tournament["game_id"], status="active"
        )
        captain_team = next(
            (t for t in game_teams if t["captain_id"] == user["user_id"]), None
        )
        if captain_team is not None:
            captain_registration = tournaments_system.get_team_registration(
                conn, tournament_id, captain_team["team_id"]
            )

    return render_template(
        "tournaments/detail.html",
        tournament=tournament,
        games=games,
        is_assigned_organizer=is_assigned_organizer,
        overview=overview,
        bracket_exists=bracket_exists,
        bracket_match_count=len(bracket_matches),
        captain_team=captain_team,
        captain_registration=captain_registration,
    )


@views_bp.route("/<int:tournament_id>/edit", methods=["POST"])
@role_required("organizer")
def edit(tournament_id: int):
    user = get_current_user()
    try:
        tournaments_system.update_tournament(
            get_db(),
            tournament_id,
            user["user_id"],
            game_id=request.form.get("game_id"),
            name=request.form.get("name"),
            description=request.form.get("description"),
            start_date=request.form.get("start_date"),
            end_date=request.form.get("end_date"),
            max_teams=request.form.get("max_teams"),
            prize_pool=request.form.get("prize_pool"),
        )
        flash("Draft tournament updated.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("tournaments.detail", tournament_id=tournament_id))


@views_bp.route("/<int:tournament_id>/open", methods=["POST"])
@role_required("organizer")
def open_registration_action(tournament_id: int):
    user = get_current_user()
    note = (request.form.get("note") or "").strip() or None
    try:
        tournaments_system.open_registration(
            get_db(), tournament_id, user["user_id"], note=note
        )
        flash("Registration is now open for teams.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("tournaments.detail", tournament_id=tournament_id))


@views_bp.route("/<int:tournament_id>/close", methods=["POST"])
@role_required("organizer")
def close_registration_action(tournament_id: int):
    user = get_current_user()
    note = (request.form.get("note") or "").strip() or None
    try:
        tournaments_system.close_registration(
            get_db(), tournament_id, user["user_id"], note=note
        )
        flash(
            "Registrations closed. You can now assign final seeds and generate the bracket.",
            "success",
        )
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("tournaments.detail", tournament_id=tournament_id))


@views_bp.route("/<int:tournament_id>/start", methods=["POST"])
@role_required("organizer")
def start_tournament_action(tournament_id: int):
    user = get_current_user()
    note = (request.form.get("note") or "").strip() or None
    try:
        tournaments_system.start_tournament(
            get_db(), tournament_id, user["user_id"], note=note
        )
        flash("Tournament is now LIVE! Bracket and seeds are locked.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("tournaments.detail", tournament_id=tournament_id))


@views_bp.route("/<int:tournament_id>/cancel", methods=["POST"])
@role_required("organizer")
def cancel_tournament_action(tournament_id: int):
    user = get_current_user()
    note = (request.form.get("note") or "").strip() or None
    try:
        tournaments_system.cancel_tournament(
            get_db(), tournament_id, user["user_id"], note=note
        )
        flash("Tournament cancelled.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("tournaments.detail", tournament_id=tournament_id))


# ---------------------------------------------------------------------------
# FR-006..FR-009: Captain & Organizer Registration / Seed Actions
# ---------------------------------------------------------------------------


@views_bp.route("/<int:tournament_id>/register", methods=["POST"])
@login_required
def register_action(tournament_id: int):
    user = get_current_user()
    team_id = request.form.get("team_id")
    try:
        tournaments_system.register_team(
            get_db(), tournament_id, team_id, user["user_id"]
        )
        flash("Registration submitted! Waiting for organizer approval.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("tournaments.detail", tournament_id=tournament_id))


@views_bp.route("/registrations/<int:registration_id>/withdraw", methods=["POST"])
@login_required
def withdraw_action(registration_id: int):
    user = get_current_user()
    fallback_tid = request.form.get("tournament_id", type=int)
    try:
        reg = tournaments_system.withdraw_registration(
            get_db(), registration_id, user["user_id"]
        )
        flash("Registration withdrawn.", "success")
        return _redirect_tournament(reg["tournament_id"])
    except DomainError as exc:
        flash(str(exc), "error")
        return _redirect_tournament(fallback_tid)


@views_bp.route("/registrations/<int:registration_id>/approve", methods=["POST"])
@role_required("organizer")
def approve_action(registration_id: int):
    user = get_current_user()
    fallback_tid = request.form.get("tournament_id", type=int)
    try:
        reg = tournaments_system.approve_registration(
            get_db(), registration_id, user["user_id"]
        )
        flash("Team registration approved.", "success")
        return _redirect_tournament(reg["tournament_id"])
    except DomainError as exc:
        flash(str(exc), "error")
        return _redirect_tournament(fallback_tid)


@views_bp.route("/registrations/<int:registration_id>/reject", methods=["POST"])
@role_required("organizer")
def reject_action(registration_id: int):
    user = get_current_user()
    fallback_tid = request.form.get("tournament_id", type=int)
    try:
        reg = tournaments_system.reject_registration(
            get_db(), registration_id, user["user_id"]
        )
        flash("Team registration rejected.", "success")
        return _redirect_tournament(reg["tournament_id"])
    except DomainError as exc:
        flash(str(exc), "error")
        return _redirect_tournament(fallback_tid)


@views_bp.route("/registrations/<int:registration_id>/seed", methods=["POST"])
@role_required("organizer")
def seed_action(registration_id: int):
    user = get_current_user()
    fallback_tid = request.form.get("tournament_id", type=int)
    seed_raw = (request.form.get("seed") or "").strip()
    seed_val = None if seed_raw == "" else seed_raw
    try:
        reg = tournaments_system.update_seed(
            get_db(), registration_id, user["user_id"], seed_val
        )
        if reg["seed"] is None:
            flash("Seed cleared.", "success")
        else:
            flash(f"Assigned Seed #{reg['seed']}.", "success")
        return _redirect_tournament(reg["tournament_id"])
    except DomainError as exc:
        flash(str(exc), "error")
        return _redirect_tournament(fallback_tid)
