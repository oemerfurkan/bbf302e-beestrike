"""HTML views for tournament brackets, upcoming matches, team paths, and report reviews.

Owner:  Muhammet Ahmet Saydam
Prefix: /matches (registered in app/__init__.py)
Core:   app.system.matches (Flask-free domain + raw SQL layer)
Spec:   docs/matches.md (FR-001..FR-010), docs/endpoints.md §5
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


def _round_label(round_no: int, total_rounds: int) -> str:
    if total_rounds <= 1 or round_no == total_rounds:
        return "Grand Final"
    if round_no == total_rounds - 1:
        return "Semifinals"
    if round_no == total_rounds - 2:
        return "Quarterfinals"
    return f"Round {round_no}"


def _redirect_bracket(
    tournament_id: int | None, fallback_endpoint: str = "matches.upcoming"
):
    if tournament_id:
        return redirect(url_for("matches.bracket", tournament_id=tournament_id))
    return redirect(url_for(fallback_endpoint))


# ---------------------------------------------------------------------------
# Public read views (FR-001)
# ---------------------------------------------------------------------------


@views_bp.route("", methods=["GET"])
@views_bp.route("/", methods=["GET"])
def index():
    return redirect(url_for("matches.upcoming"))


@views_bp.route("/upcoming", methods=["GET"])
def upcoming():
    conn = get_db()
    tid_raw = (request.args.get("tournament_id") or "").strip()
    tournament_id = int(tid_raw) if tid_raw.isdigit() else None

    matches = matches_system.get_upcoming_matches(conn, tournament_id=tournament_id)

    # Active tournaments for filter dropdown
    closed = tournaments_system.list_tournaments(conn, status="registration_closed")
    ongoing = tournaments_system.list_tournaments(conn, status="ongoing")
    active_tournaments = sorted(
        ongoing + closed,
        key=lambda t: (t["status"] != "ongoing", t["start_date"], t["tournament_id"]),
    )

    user = get_current_user()
    is_organizer = bool(user and "organizer" in user["roles"])

    return render_template(
        "matches/upcoming.html",
        matches=matches,
        active_tournaments=active_tournaments,
        selected_tournament_id=tournament_id,
        is_organizer=is_organizer,
    )


@views_bp.route("/tournaments/<int:tournament_id>", methods=["GET"])
def bracket(tournament_id: int):
    conn = get_db()
    try:
        tournament = tournaments_system.get_tournament(conn, tournament_id)
    except NotFoundError as exc:
        return _render_error(404, "Tournament Not Found", str(exc))

    all_matches = matches_system.get_bracket(conn, tournament_id)
    user = get_current_user()
    is_assigned_organizer = bool(
        user
        and "organizer" in user["roles"]
        and tournament["organizer_id"] == user["user_id"]
    )

    # Identify if signed-in user captains an active team in this game
    captain_team_id: int | None = None
    if user is not None:
        game_teams = teams_system.list_teams(
            conn, game_id=tournament["game_id"], status="active"
        )
        cap_team = next(
            (t for t in game_teams if t["captain_id"] == user["user_id"]), None
        )
        if cap_team is not None:
            captain_team_id = cap_team["team_id"]

    # Load match reports for assigned organizer (skip bye + completed — no new reports possible)
    reports_by_match: dict[int, list[dict]] = {}
    conflict_match_ids: set[int] = set()
    pending_report_count: int = 0
    if is_assigned_organizer:
        for m in all_matches:
            if m["status"] not in ("bye", "completed"):
                reps = matches_system.list_reports(conn, m["match_id"], user["user_id"])
                reports_by_match[m["match_id"]] = reps
                pending = [r for r in reps if r["status"] == "pending"]
                pending_report_count += len(pending)
                if len({r["winner_team_id"] for r in pending}) > 1:
                    conflict_match_ids.add(m["match_id"])

    # Captain's pending reports in this tournament (to show "pending review" state in UI)
    captain_pending_match_ids: set[int] = set()
    if captain_team_id:
        captain_pending_match_ids = matches_system.get_captain_pending_match_ids(
            conn, tournament_id, captain_team_id
        )

    # Group matches by round for horizontal bracket rendering
    rounds_map: dict[int, list[dict]] = {}
    for m in all_matches:
        rounds_map.setdefault(int(m["round_no"]), []).append(m)

    total_rounds = max(rounds_map.keys()) if rounds_map else 0
    rounds = []
    for r_no in sorted(rounds_map.keys()):
        r_matches = rounds_map[r_no]
        non_bye = [m for m in r_matches if m["status"] != "bye"]
        rep_match = non_bye[0] if non_bye else r_matches[0]
        rounds.append(
            {
                "round_no": r_no,
                "label": _round_label(r_no, total_rounds),
                "best_of": rep_match["best_of"],
                "format_target_match_id": non_bye[0]["match_id"] if non_bye else None,
                "matches": r_matches,
            }
        )

    return render_template(
        "matches/bracket.html",
        tournament=tournament,
        rounds=rounds,
        total_matches=len(all_matches),
        is_assigned_organizer=is_assigned_organizer,
        captain_team_id=captain_team_id,
        captain_pending_match_ids=captain_pending_match_ids,
        reports_by_match=reports_by_match,
        conflict_match_ids=conflict_match_ids,
        pending_report_count=pending_report_count,
    )


@views_bp.route("/tournaments/<int:tournament_id>/path/<int:team_id>", methods=["GET"])
def team_path(tournament_id: int, team_id: int):
    conn = get_db()
    try:
        tournament = tournaments_system.get_tournament(conn, tournament_id)
        team, _roster = teams_system.get_team_detail(conn, team_id)
        path = matches_system.get_team_path(conn, tournament_id, team_id)
    except NotFoundError as exc:
        return _render_error(404, "Not Found", str(exc))

    return render_template(
        "matches/team_path.html",
        tournament=tournament,
        team=team,
        path=path,
    )


# ---------------------------------------------------------------------------
# FR-007: Organizer report review queue
# ---------------------------------------------------------------------------


@views_bp.route("/needs-review", methods=["GET"])
@role_required("organizer")
def needs_review():
    conn = get_db()
    user = get_current_user()
    tid_raw = (request.args.get("tournament_id") or "").strip()
    tournament_id = int(tid_raw) if tid_raw.isdigit() else None

    try:
        queue = matches_system.get_matches_needing_review(
            conn, user["user_id"], tournament_id=tournament_id
        )
    except AuthorizationError as exc:
        return _render_error(403, "Access Denied", str(exc))
    except NotFoundError as exc:
        return _render_error(404, "Tournament Not Found", str(exc))

    enriched = []
    for item in queue:
        reports = matches_system.list_reports(conn, item["match_id"], user["user_id"])
        pending_reports = [r for r in reports if r["status"] == "pending"]
        enriched.append({"match": item, "reports": pending_reports})

    # Organizer's own ongoing tournaments for filter
    my_ongoing = [
        t
        for t in tournaments_system.list_tournaments(conn, status="ongoing")
        if t["organizer_id"] == user["user_id"]
    ]

    return render_template(
        "matches/needs_review.html",
        items=enriched,
        my_ongoing=my_ongoing,
        selected_tournament_id=tournament_id,
    )


# ---------------------------------------------------------------------------
# POST form actions (PRG) — FR-002..FR-010
# ---------------------------------------------------------------------------


@views_bp.route("/tournaments/<int:tournament_id>/generate", methods=["POST"])
@role_required("organizer")
def generate_bracket_action(tournament_id: int):
    user = get_current_user()
    best_of = request.form.get("best_of", default=1, type=int)
    try:
        res = matches_system.generate_bracket(
            get_db(), tournament_id, user["user_id"], best_of=best_of
        )
        flash(
            f"Bracket generated ({res['matches_created']} matches, Bo{res['best_of']}).",
            "success",
        )
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("matches.bracket", tournament_id=tournament_id))


@views_bp.route("/<int:match_id>/schedule", methods=["POST"])
@role_required("organizer")
def schedule_match_action(match_id: int):
    user = get_current_user()
    tournament_id = request.form.get("tournament_id", type=int)
    scheduled_at = (request.form.get("scheduled_at") or "").strip()
    try:
        row = matches_system.schedule_match(
            get_db(), match_id, user["user_id"], scheduled_at
        )
        flash("Match schedule updated.", "success")
        return _redirect_bracket(row["tournament_id"])
    except DomainError as exc:
        flash(str(exc), "error")
        return _redirect_bracket(tournament_id)


@views_bp.route("/<int:match_id>/format", methods=["POST"])
@role_required("organizer")
def format_round_action(match_id: int):
    user = get_current_user()
    tournament_id = request.form.get("tournament_id", type=int)
    best_of = request.form.get("best_of", type=int)
    try:
        res = matches_system.set_round_format(
            get_db(), match_id, user["user_id"], best_of
        )
        flash(
            f"Round {res['round_no']} updated to Best of {res['best_of']}.",
            "success",
        )
        return _redirect_bracket(res["tournament_id"])
    except DomainError as exc:
        flash(str(exc), "error")
        return _redirect_bracket(tournament_id)


@views_bp.route("/<int:match_id>/result", methods=["POST"])
@role_required("organizer")
def enter_result_action(match_id: int):
    user = get_current_user()
    tournament_id = request.form.get("tournament_id", type=int)
    try:
        matches_system.enter_result(
            get_db(),
            match_id,
            user["user_id"],
            team1_score=request.form.get("team1_score"),
            team2_score=request.form.get("team2_score"),
            winner_team_id=request.form.get("winner_team_id"),
        )
        flash("Official match result saved and winner advanced.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return _redirect_bracket(tournament_id)


@views_bp.route("/<int:match_id>/reports", methods=["POST"])
@login_required
def submit_report_action(match_id: int):
    user = get_current_user()
    tournament_id = request.form.get("tournament_id", type=int)
    try:
        matches_system.submit_report(
            get_db(),
            match_id,
            user["user_id"],
            reporting_team_id=request.form.get("reporting_team_id"),
            team1_score=request.form.get("team1_score"),
            team2_score=request.form.get("team2_score"),
            winner_team_id=request.form.get("winner_team_id"),
        )
        flash("Match report submitted for organizer confirmation.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return _redirect_bracket(tournament_id)


def _redirect_review(review_filter_id: int | None):
    """Redirect back to needs_review, preserving the user's active filter (or no filter)."""
    if review_filter_id:
        return redirect(url_for("matches.needs_review", tournament_id=review_filter_id))
    return redirect(url_for("matches.needs_review"))


@views_bp.route("/reports/<int:report_id>/confirm", methods=["POST"])
@role_required("organizer")
def confirm_report_action(report_id: int):
    user = get_current_user()
    tournament_id = request.form.get("tournament_id", type=int)
    return_to = request.form.get("return_to")
    review_filter_raw = (request.form.get("review_filter_id") or "").strip()
    review_filter_id = int(review_filter_raw) if review_filter_raw.isdigit() else None
    try:
        matches_system.confirm_report(get_db(), report_id, user["user_id"])
        flash(
            "Report confirmed as official match result and winner advanced.", "success"
        )
    except DomainError as exc:
        flash(str(exc), "error")
    if return_to == "review":
        return _redirect_review(review_filter_id)
    return _redirect_bracket(tournament_id, fallback_endpoint="matches.needs_review")


@views_bp.route("/reports/<int:report_id>/reject", methods=["POST"])
@role_required("organizer")
def reject_report_action(report_id: int):
    user = get_current_user()
    tournament_id = request.form.get("tournament_id", type=int)
    return_to = request.form.get("return_to")
    review_filter_raw = (request.form.get("review_filter_id") or "").strip()
    review_filter_id = int(review_filter_raw) if review_filter_raw.isdigit() else None
    try:
        matches_system.reject_report(get_db(), report_id, user["user_id"])
        flash("Match report rejected.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    if return_to == "review":
        return _redirect_review(review_filter_id)
    return _redirect_bracket(tournament_id, fallback_endpoint="matches.needs_review")
