"""HTML views for the Teams & Games module (thin layer over app.system.teams).

Owner:  Doğukan Duran
Prefix: /teams (registered in app/__init__.py)
Core:   app.system.teams (Flask-free domain + raw SQL layer)
Spec:   docs/teams.md, docs/endpoints.md
"""

from __future__ import annotations

from flask import flash, redirect, render_template, request, session, url_for

from app import db
from app.blueprints.users.routes import get_current_user, login_required, role_required
from app.system import teams as teams_system
from app.system.core.errors import DomainError, NotFoundError

from . import views_bp


# ---------------------------------------------------------------------------
# Games Catalog UI (FR-001..FR-004)
# ---------------------------------------------------------------------------


@views_bp.route("/games", methods=["GET"])
def games_page():
    games = teams_system.list_games(db.get_db())
    user = get_current_user()
    is_admin = bool(user and "admin" in (user.get("roles") or []))
    draft_game = session.pop("games_create_draft", None) or {}
    return render_template(
        "teams/games.html",
        games=games,
        is_admin=is_admin,
        draft_game=draft_game,
    )


@views_bp.route("/games/create", methods=["POST"])
@role_required("admin")
def games_create_action():
    name = (request.form.get("name") or "").strip()
    genre = (request.form.get("genre") or "").strip() or None
    team_size_raw = (request.form.get("team_size") or "").strip()
    draft = {"name": name, "genre": genre or "", "team_size": team_size_raw}

    try:
        team_size = int(team_size_raw)
    except ValueError:
        session["games_create_draft"] = draft
        flash("Team size must be an integer between 1 and 10.", "error")
        return redirect(url_for("teams.games_page"))

    try:
        game = teams_system.create_game(
            db.get_db(), name=name, genre=genre, team_size=team_size
        )
        flash(f"Game '{game['name']}' created.", "success")
    except DomainError as exc:
        session["games_create_draft"] = draft
        flash(str(exc), "error")
    return redirect(url_for("teams.games_page"))


@views_bp.route("/games/<int:game_id>/update", methods=["POST"])
@role_required("admin")
def games_update_action(game_id: int):
    name = (request.form.get("name") or "").strip()
    genre = (request.form.get("genre") or "").strip() or None
    team_size_raw = (request.form.get("team_size") or "").strip()

    try:
        team_size = int(team_size_raw)
    except ValueError:
        flash("Team size must be an integer between 1 and 10.", "error")
        return redirect(url_for("teams.games_page"))

    try:
        game = teams_system.update_game(
            db.get_db(), game_id, name=name, genre=genre, team_size=team_size
        )
        flash(f"Game '{game['name']}' updated.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("teams.games_page"))


@views_bp.route("/games/<int:game_id>/delete", methods=["POST"])
@role_required("admin")
def games_delete_action(game_id: int):
    try:
        teams_system.delete_game(db.get_db(), game_id)
        flash("Game deleted.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("teams.games_page"))


# ---------------------------------------------------------------------------
# Teams Search & Create UI (FR-005, FR-006, Q-04)
# ---------------------------------------------------------------------------


@views_bp.route("", methods=["GET"])
@views_bp.route("/", methods=["GET"])
def teams_page():
    q = (request.args.get("q") or "").strip()
    game_id_raw = (request.args.get("game_id") or "").strip()
    game_id = int(game_id_raw) if game_id_raw.isdigit() else None
    status = (request.args.get("status") or "").strip().lower() or None
    if status not in ("active", "disbanded"):
        status = None

    conn = db.get_db()
    games = teams_system.list_games(conn)
    teams = teams_system.list_teams(conn, q=q or None, game_id=game_id, status=status)
    draft_team = session.pop("teams_create_draft", None) or {}
    return render_template(
        "teams/list.html",
        teams=teams,
        games=games,
        q=q,
        selected_game_id=game_id,
        selected_status=status or "",
        draft_team=draft_team,
    )


@views_bp.route("/create", methods=["POST"])
@login_required
def teams_create_action():
    user = get_current_user()
    game_id_raw = (request.form.get("game_id") or "").strip()
    name = (request.form.get("name") or "").strip()
    tag = (request.form.get("tag") or "").strip()
    draft = {"game_id": game_id_raw, "name": name, "tag": tag}

    if not game_id_raw.isdigit() or int(game_id_raw) <= 0:
        session["teams_create_draft"] = draft
        flash("Please select a valid game.", "error")
        return redirect(url_for("teams.teams_page"))

    try:
        team = teams_system.create_team(
            db.get_db(),
            actor_user_id=user["user_id"],
            game_id=int(game_id_raw),
            name=name,
            tag=tag,
        )
        flash(f"Team '{team['name']}' [{team['tag']}] created!", "success")
        return redirect(url_for("teams.team_detail_page", team_id=team["team_id"]))
    except DomainError as exc:
        session["teams_create_draft"] = draft
        flash(str(exc), "error")
        return redirect(url_for("teams.teams_page"))


# ---------------------------------------------------------------------------
# Team Detail, Roster Management & Join Requests UI (FR-007..FR-013, Q-05)
# ---------------------------------------------------------------------------


def _get_join_request_state(
    conn, *, user_id: int, team_id: int, game_id: int
) -> tuple[bool, bool]:
    """Return (has_pending_request_for_team, in_other_active_team_in_game)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT 1
            FROM join_requests
            WHERE team_id = %s AND user_id = %s AND status = 'pending'
            LIMIT 1
            """,
            (team_id, user_id),
        )
        has_pending = cur.fetchone() is not None

        cur.execute(
            """
            SELECT 1
            FROM team_memberships tm
            JOIN teams t ON tm.team_id = t.team_id
            WHERE tm.user_id = %s
              AND tm.left_at IS NULL
              AND t.game_id = %s
              AND t.team_id <> %s
            LIMIT 1
            """,
            (user_id, game_id, team_id),
        )
        in_other_team = cur.fetchone() is not None

    return has_pending, in_other_team


@views_bp.route("/<int:team_id>", methods=["GET"])
def team_detail_page(team_id: int):
    conn = db.get_db()
    try:
        team, roster = teams_system.get_team_detail(conn, team_id)
    except NotFoundError as exc:
        return (
            render_template(
                "error.html",
                status_code=404,
                error_title="Team Not Found",
                error_message=str(exc),
            ),
            404,
        )

    active_roster = [r for r in roster if r["left_at"] is None]
    past_roster = [r for r in roster if r["left_at"] is not None]

    user = get_current_user()
    is_captain = bool(
        user and team["captain_id"] == user["user_id"] and team["status"] == "active"
    )
    is_member = bool(
        user and any(r["user_id"] == user["user_id"] for r in active_roster)
    )

    pending_requests = []
    if is_captain:
        pending_requests = teams_system.list_team_join_requests(
            conn, team_id=team_id, actor_user_id=user["user_id"]
        )

    has_pending_join_request = False
    in_other_active_team_in_game = False
    if user and not is_member and team["status"] == "active":
        has_pending_join_request, in_other_active_team_in_game = _get_join_request_state(
            conn,
            user_id=user["user_id"],
            team_id=team_id,
            game_id=team["game_id"],
        )

    return render_template(
        "teams/detail.html",
        team=team,
        active_roster=active_roster,
        past_roster=past_roster,
        is_captain=is_captain,
        is_member=is_member,
        pending_requests=pending_requests,
        has_pending_join_request=has_pending_join_request,
        in_other_active_team_in_game=in_other_active_team_in_game,
    )


@views_bp.route("/<int:team_id>/join", methods=["POST"])
@login_required
def team_join_action(team_id: int):
    user = get_current_user()
    message = (request.form.get("message") or "").strip() or None

    try:
        teams_system.send_join_request(
            db.get_db(),
            team_id=team_id,
            actor_user_id=user["user_id"],
            message=message,
        )
        flash("Join request sent!", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("teams.team_detail_page", team_id=team_id))


@views_bp.route(
    "/<int:team_id>/join-requests/<int:request_id>/decide", methods=["POST"]
)
@login_required
def team_decide_request_action(team_id: int, request_id: int):
    user = get_current_user()
    decision = (request.form.get("decision") or "").strip().lower()

    try:
        teams_system.decide_join_request(
            db.get_db(),
            request_id=request_id,
            actor_user_id=user["user_id"],
            decision=decision,
        )
        if decision == "accepted":
            flash("Join request accepted!", "success")
        else:
            flash("Join request rejected.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("teams.team_detail_page", team_id=team_id))


@views_bp.route("/<int:team_id>/members/<int:member_user_id>/remove", methods=["POST"])
@login_required
def team_remove_member_action(team_id: int, member_user_id: int):
    user = get_current_user()
    try:
        teams_system.remove_member(
            db.get_db(),
            team_id=team_id,
            actor_user_id=user["user_id"],
            member_user_id=member_user_id,
        )
        flash("Member removed from roster.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("teams.team_detail_page", team_id=team_id))


@views_bp.route("/<int:team_id>/captain/<int:new_captain_id>", methods=["POST"])
@login_required
def team_transfer_captain_action(team_id: int, new_captain_id: int):
    user = get_current_user()
    try:
        teams_system.transfer_captain(
            db.get_db(),
            team_id=team_id,
            actor_user_id=user["user_id"],
            new_captain_id=new_captain_id,
        )
        flash("Captaincy transferred.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("teams.team_detail_page", team_id=team_id))


@views_bp.route("/<int:team_id>/disband", methods=["POST"])
@login_required
def team_disband_action(team_id: int):
    user = get_current_user()
    try:
        teams_system.disband_team(
            db.get_db(), team_id=team_id, actor_user_id=user["user_id"]
        )
        flash("Team disbanded.", "success")
    except DomainError as exc:
        flash(str(exc), "error")
    return redirect(url_for("teams.team_detail_page", team_id=team_id))