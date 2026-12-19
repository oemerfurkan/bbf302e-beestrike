"""HTML views for the Teams module (games catalog, teams, roster, join requests).

Owner: Doğukan Duran
All queries are raw, parameterized SQL through app.db (no ORM).
"""
from __future__ import annotations

import psycopg
from flask import flash, redirect, render_template, request, url_for

from app import db
from app.blueprints.users.routes import get_current_user, login_required, role_required

from . import bp
from .routes import (
    _has_active_tournament_registration,
    _lock_team_for_captain,
    _reject_other_pending_join_requests_in_game,
)


# ---------------------------------------------------------------------------
# Games Catalog UI (FR-001, FR-002, FR-003, FR-004)
# ---------------------------------------------------------------------------


@bp.route("/games/view", methods=["GET"])
def games_page():
    games = db.query_all(
        """
        SELECT game_id, name, genre, team_size, created_at
        FROM games
        ORDER BY name ASC
        """
    )
    user = get_current_user()
    is_admin = bool(user and "admin" in (user.get("roles") or []))
    return render_template("teams/games.html", games=games, is_admin=is_admin)


@bp.route("/games/view/create", methods=["POST"])
@role_required("admin")
def games_create_action():
    name = (request.form.get("name") or "").strip()
    genre = (request.form.get("genre") or "").strip() or None
    team_size_raw = (request.form.get("team_size") or "").strip()

    if not name or len(name) > 80:
        flash("Game name is required (max 80 chars).", "error")
        return redirect(url_for("teams.games_page"))
    if genre and len(genre) > 40:
        flash("Genre must be at most 40 characters.", "error")
        return redirect(url_for("teams.games_page"))
    try:
        team_size = int(team_size_raw)
        if not (1 <= team_size <= 10):
            raise ValueError
    except ValueError:
        flash("Team size must be an integer between 1 and 10.", "error")
        return redirect(url_for("teams.games_page"))

    conn = db.get_db()
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM games WHERE LOWER(name) = LOWER(%s) LIMIT 1",
                    (name,),
                )
                if cur.fetchone() is not None:
                    flash("A game with this name already exists.", "error")
                    return redirect(url_for("teams.games_page"))

                cur.execute(
                    "INSERT INTO games (name, genre, team_size) VALUES (%s, %s, %s)",
                    (name, genre, team_size),
                )
        flash(f"Game '{name}' created.", "success")
    except psycopg.errors.UniqueViolation:
        flash("A game with this name already exists.", "error")
    return redirect(url_for("teams.games_page"))


@bp.route("/games/view/<int:game_id>/update", methods=["POST"])
@role_required("admin")
def games_update_action(game_id: int):
    name = (request.form.get("name") or "").strip()
    genre = (request.form.get("genre") or "").strip() or None
    team_size_raw = (request.form.get("team_size") or "").strip()

    if not name or len(name) > 80:
        flash("Game name is required (max 80 chars).", "error")
        return redirect(url_for("teams.games_page"))
    if genre and len(genre) > 40:
        flash("Genre must be at most 40 characters.", "error")
        return redirect(url_for("teams.games_page"))
    try:
        team_size = int(team_size_raw)
        if not (1 <= team_size <= 10):
            raise ValueError
    except ValueError:
        flash("Team size must be an integer between 1 and 10.", "error")
        return redirect(url_for("teams.games_page"))

    conn = db.get_db()
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT game_id, team_size FROM games WHERE game_id = %s FOR UPDATE",
                    (game_id,),
                )
                existing = cur.fetchone()
                if existing is None:
                    flash("Game not found.", "error")
                    return redirect(url_for("teams.games_page"))

                cur.execute(
                    "SELECT 1 FROM games WHERE LOWER(name) = LOWER(%s) AND game_id <> %s LIMIT 1",
                    (name, game_id),
                )
                if cur.fetchone() is not None:
                    flash("A game with this name already exists.", "error")
                    return redirect(url_for("teams.games_page"))

                if team_size != existing["team_size"]:
                    cur.execute(
                        """
                        SELECT 1 FROM tournaments
                        WHERE game_id = %s AND status NOT IN ('finished', 'cancelled')
                        LIMIT 1
                        """,
                        (game_id,),
                    )
                    if cur.fetchone() is not None:
                        flash("Cannot change team size while an active tournament exists for this game.", "error")
                        return redirect(url_for("teams.games_page"))

                    cur.execute(
                        """
                        SELECT COALESCE(MAX(roster_count), 0) AS max_roster
                        FROM (
                            SELECT COUNT(tm.membership_id) AS roster_count
                            FROM teams t
                            LEFT JOIN team_memberships tm
                              ON tm.team_id = t.team_id AND tm.left_at IS NULL
                            WHERE t.game_id = %s AND t.status = 'active'
                            GROUP BY t.team_id
                        ) sub
                        """,
                        (game_id,),
                    )
                    max_roster = cur.fetchone()["max_roster"]
                    if team_size < max_roster:
                        flash(f"Team size cannot be lower than the largest active roster ({max_roster}).", "error")
                        return redirect(url_for("teams.games_page"))

                cur.execute(
                    "UPDATE games SET name = %s, genre = %s, team_size = %s WHERE game_id = %s",
                    (name, genre, team_size, game_id),
                )
        flash(f"Game '{name}' updated.", "success")
    except psycopg.errors.UniqueViolation:
        flash("A game with this name already exists.", "error")
    return redirect(url_for("teams.games_page"))


@bp.route("/games/view/<int:game_id>/delete", methods=["POST"])
@role_required("admin")
def games_delete_action(game_id: int):
    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute("SELECT game_id, name FROM games WHERE game_id = %s FOR UPDATE", (game_id,))
            game = cur.fetchone()
            if game is None:
                flash("Game not found.", "error")
                return redirect(url_for("teams.games_page"))

            cur.execute("SELECT 1 FROM teams WHERE game_id = %s LIMIT 1", (game_id,))
            if cur.fetchone() is not None:
                flash("Cannot delete game because teams reference it.", "error")
                return redirect(url_for("teams.games_page"))

            cur.execute("SELECT 1 FROM tournaments WHERE game_id = %s LIMIT 1", (game_id,))
            if cur.fetchone() is not None:
                flash("Cannot delete game because tournaments reference it.", "error")
                return redirect(url_for("teams.games_page"))

            cur.execute("DELETE FROM games WHERE game_id = %s", (game_id,))
    flash(f"Game '{game['name']}' deleted.", "success")
    return redirect(url_for("teams.games_page"))


# ---------------------------------------------------------------------------
# Teams Search & Create UI (FR-005, FR-006, Q-04)
# ---------------------------------------------------------------------------


@bp.route("/view", methods=["GET"])
def teams_page():
    q = (request.args.get("q") or "").strip()
    like_term = f"%{q}%" if q else None
    game_id_raw = (request.args.get("game_id") or "").strip()
    game_id = int(game_id_raw) if game_id_raw.isdigit() else None
    status = (request.args.get("status") or "").strip().lower() or None
    if status not in ("active", "disbanded"):
        status = None

    games = db.query_all("SELECT game_id, name, team_size FROM games ORDER BY name ASC")
    teams = db.query_all(
        """
        SELECT
            t.team_id,
            t.name AS team_name,
            t.tag,
            g.game_id,
            g.name AS game_name,
            t.captain_id,
            u.username AS captain_username,
            pp.gamertag AS captain_gamertag,
            COUNT(tm.membership_id) AS current_roster_size,
            g.team_size AS max_roster_size,
            t.status,
            t.created_at
        FROM teams t
        JOIN games g ON t.game_id = g.game_id
        JOIN users u ON t.captain_id = u.user_id
        LEFT JOIN player_profiles pp ON u.user_id = pp.user_id
        LEFT JOIN team_memberships tm ON t.team_id = tm.team_id AND tm.left_at IS NULL
        WHERE (%s::VARCHAR IS NULL OR t.status = %s::VARCHAR)
          AND (%s::INTEGER IS NULL OR t.game_id = %s::INTEGER)
          AND (%s::VARCHAR IS NULL OR t.name ILIKE %s::VARCHAR OR t.tag ILIKE %s::VARCHAR)
        GROUP BY
            t.team_id, t.name, t.tag, g.game_id, g.name,
            t.captain_id, u.username, pp.gamertag,
            g.team_size, t.status, t.created_at
        ORDER BY (t.status = 'active') DESC, t.created_at DESC
        """,
        (status, status, game_id, game_id, like_term, like_term, like_term),
    )
    return render_template(
        "teams/list.html",
        teams=teams,
        games=games,
        q=q,
        selected_game_id=game_id,
        selected_status=status or "",
    )


@bp.route("/view/create", methods=["POST"])
@login_required
def teams_create_action():
    user = get_current_user()
    game_id_raw = (request.form.get("game_id") or "").strip()
    name = (request.form.get("name") or "").strip()
    tag = (request.form.get("tag") or "").strip()

    if not game_id_raw.isdigit() or int(game_id_raw) <= 0:
        flash("Please select a valid game.", "error")
        return redirect(url_for("teams.teams_page"))
    game_id = int(game_id_raw)

    if not name or len(name) > 60:
        flash("Team name is required (max 60 chars).", "error")
        return redirect(url_for("teams.teams_page"))
    if not (2 <= len(tag) <= 6):
        flash("Team tag must be between 2 and 6 characters.", "error")
        return redirect(url_for("teams.teams_page"))

    conn = db.get_db()
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute("SELECT game_id FROM games WHERE game_id = %s", (game_id,))
                if cur.fetchone() is None:
                    flash("Selected game not found.", "error")
                    return redirect(url_for("teams.teams_page"))

                cur.execute(
                    "SELECT is_active FROM users WHERE user_id = %s FOR UPDATE",
                    (user["user_id"],),
                )
                u_row = cur.fetchone()
                if u_row is None or not u_row["is_active"]:
                    flash("Your account is inactive.", "error")
                    return redirect(url_for("teams.teams_page"))

                cur.execute(
                    """
                    SELECT 1 FROM team_memberships tm
                    JOIN teams t ON tm.team_id = t.team_id
                    WHERE tm.user_id = %s AND tm.left_at IS NULL AND t.game_id = %s
                    LIMIT 1
                    """,
                    (user["user_id"], game_id),
                )
                if cur.fetchone() is not None:
                    flash("You already belong to an active team in this game.", "error")
                    return redirect(url_for("teams.teams_page"))

                cur.execute(
                    """
                    SELECT 1 FROM teams
                    WHERE game_id = %s AND status = 'active'
                      AND (LOWER(name) = LOWER(%s) OR LOWER(tag) = LOWER(%s))
                    LIMIT 1
                    """,
                    (game_id, name, tag),
                )
                if cur.fetchone() is not None:
                    flash("An active team with this name or tag already exists in this game.", "error")
                    return redirect(url_for("teams.teams_page"))

                cur.execute(
                    """
                    WITH new_team AS (
                        INSERT INTO teams (game_id, name, tag, captain_id)
                        VALUES (%s, %s, %s, %s)
                        RETURNING team_id, game_id, captain_id, created_at
                    ),
                    captain_member AS (
                        INSERT INTO team_memberships (team_id, user_id, joined_at)
                        SELECT team_id, captain_id, created_at FROM new_team
                    )
                    SELECT team_id FROM new_team
                    """,
                    (game_id, name, tag, user["user_id"]),
                )
                new_team_id = cur.fetchone()["team_id"]
                _reject_other_pending_join_requests_in_game(cur, user["user_id"], game_id)

        flash(f"Team '{name}' [{tag}] created!", "success")
        return redirect(url_for("teams.team_detail_page", team_id=new_team_id))
    except psycopg.errors.UniqueViolation:
        flash("A team with this name or tag already exists in this game.", "error")
        return redirect(url_for("teams.teams_page"))


# ---------------------------------------------------------------------------
# Team Detail, Roster Management & Join Requests UI (FR-007 to FR-013, Q-05)
# ---------------------------------------------------------------------------


@bp.route("/view/<int:team_id>", methods=["GET"])
def team_detail_page(team_id: int):
    team = db.query_one(
        """
        SELECT
            t.team_id, t.name, t.tag, t.status, t.captain_id,
            u.username AS captain_username, pp.gamertag AS captain_gamertag,
            t.created_at, t.disbanded_at,
            g.game_id, g.name AS game_name, g.team_size AS max_roster_size
        FROM teams t
        JOIN games g ON t.game_id = g.game_id
        JOIN users u ON t.captain_id = u.user_id
        LEFT JOIN player_profiles pp ON u.user_id = pp.user_id
        WHERE t.team_id = %s
        """,
        (team_id,),
    )
    if team is None:
        return render_template("error.html", error="Team not found", code=404), 404

    roster = db.query_all(
        """
        SELECT
            tm.membership_id, tm.user_id, u.username, pp.gamertag,
            tm.joined_at, tm.left_at, tm.leave_reason,
            (tm.left_at IS NULL AND tm.user_id = %s) AS is_captain
        FROM team_memberships tm
        JOIN users u ON tm.user_id = u.user_id
        LEFT JOIN player_profiles pp ON u.user_id = pp.user_id
        WHERE tm.team_id = %s
        ORDER BY (tm.left_at IS NULL) DESC, tm.joined_at ASC
        """,
        (team["captain_id"], team_id),
    )

    active_roster = [r for r in roster if r["left_at"] is None]
    past_roster = [r for r in roster if r["left_at"] is not None]

    user = get_current_user()
    is_captain = bool(user and team["captain_id"] == user["user_id"] and team["status"] == "active")
    is_member = bool(user and any(r["user_id"] == user["user_id"] for r in active_roster))

    pending_requests = []
    if is_captain:
        pending_requests = db.query_all(
            """
            SELECT
                jr.request_id, jr.user_id AS requester_id,
                u.username AS requester_username, pp.gamertag AS requester_gamertag,
                jr.message, jr.created_at,
                (
                    u.is_active
                    AND (SELECT COUNT(*) FROM team_memberships tm WHERE tm.team_id = t.team_id AND tm.left_at IS NULL) < g.team_size
                    AND NOT EXISTS (
                        SELECT 1 FROM team_memberships tm2
                        JOIN teams t2 ON tm2.team_id = t2.team_id
                        WHERE tm2.user_id = jr.user_id
                          AND tm2.left_at IS NULL
                          AND t2.game_id = t.game_id
                          AND t2.team_id <> t.team_id
                    )
                ) AS can_accept
            FROM join_requests jr
            JOIN teams t ON jr.team_id = t.team_id
            JOIN games g ON t.game_id = g.game_id
            JOIN users u ON jr.user_id = u.user_id
            LEFT JOIN player_profiles pp ON jr.user_id = pp.user_id
            WHERE t.team_id = %s AND jr.status = 'pending'
            ORDER BY jr.created_at ASC
            """,
            (team_id,),
        )
    return render_template(
        "teams/detail.html",
        team=team,
        active_roster=active_roster,
        past_roster=past_roster,
        is_captain=is_captain,
        is_member=is_member,
        pending_requests=pending_requests,
    )


@bp.route("/view/<int:team_id>/join", methods=["POST"])
@login_required
def team_join_action(team_id: int):
    user = get_current_user()
    message = (request.form.get("message") or "").strip() or None
    if message and len(message) > 300:
        flash("Message must be at most 300 characters.", "error")
        return redirect(url_for("teams.team_detail_page", team_id=team_id))

    conn = db.get_db()
    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT t.team_id, t.game_id, t.status, g.team_size
                    FROM teams t JOIN games g ON t.game_id = g.game_id
                    WHERE t.team_id = %s FOR UPDATE OF t
                    """,
                    (team_id,),
                )
                team = cur.fetchone()
                if team is None or team["status"] != "active":
                    flash("Team is not active.", "error")
                    return redirect(url_for("teams.team_detail_page", team_id=team_id))

                cur.execute(
                    "SELECT is_active FROM users WHERE user_id = %s FOR UPDATE",
                    (user["user_id"],),
                )
                u_row = cur.fetchone()
                if u_row is None or not u_row["is_active"]:
                    flash("Your account is inactive.", "error")
                    return redirect(url_for("teams.team_detail_page", team_id=team_id))

                cur.execute(
                    """
                    SELECT 1 FROM team_memberships
                    WHERE team_id = %s AND user_id = %s AND left_at IS NULL
                    LIMIT 1
                    """,
                    (team_id, user["user_id"]),
                )
                if cur.fetchone() is not None:
                    flash("You are already an active member of this team.", "error")
                    return redirect(url_for("teams.team_detail_page", team_id=team_id))

                cur.execute("SELECT COUNT(*) AS cnt FROM team_memberships WHERE team_id = %s AND left_at IS NULL", (team_id,))
                if cur.fetchone()["cnt"] >= team["team_size"]:
                    flash("Team roster is already full.", "error")
                    return redirect(url_for("teams.team_detail_page", team_id=team_id))
                cur.execute(
                    """
                    SELECT 1 FROM team_memberships tm
                    JOIN teams t2 ON tm.team_id = t2.team_id
                    WHERE tm.user_id = %s AND tm.left_at IS NULL AND t2.game_id = %s
                    LIMIT 1
                    """,
                    (user["user_id"], team["game_id"]),
                )
                if cur.fetchone() is not None:
                    flash("You already belong to an active team in this game.", "error")
                    return redirect(url_for("teams.team_detail_page", team_id=team_id))

                cur.execute(
                    "SELECT 1 FROM join_requests WHERE team_id = %s AND user_id = %s AND status = 'pending' LIMIT 1",
                    (team_id, user["user_id"]),
                )
                if cur.fetchone() is not None:
                    flash("You already have a pending join request for this team.", "error")
                    return redirect(url_for("teams.team_detail_page", team_id=team_id))

                cur.execute(
                    "INSERT INTO join_requests (team_id, user_id, message) VALUES (%s, %s, %s)",
                    (team_id, user["user_id"], message),
                )
        flash("Join request sent!", "success")
    except psycopg.errors.UniqueViolation:
        flash("You already have a pending join request for this team.", "error")
    return redirect(url_for("teams.team_detail_page", team_id=team_id))


@bp.route("/view/<int:team_id>/join-requests/<int:request_id>/decide", methods=["POST"])
@login_required
def team_decide_request_action(team_id: int, request_id: int):
    user = get_current_user()
    decision = (request.form.get("decision") or "").strip().lower()
    if decision not in ("accepted", "rejected"):
        flash("Invalid decision.", "error")
        return redirect(url_for("teams.team_detail_page", team_id=team_id))

    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT jr.request_id, jr.team_id, jr.user_id, jr.status,
                       t.captain_id, t.game_id, t.status AS team_status, g.team_size
                FROM join_requests jr
                JOIN teams t ON jr.team_id = t.team_id
                JOIN games g ON t.game_id = g.game_id
                WHERE jr.request_id = %s AND jr.team_id = %s
                FOR UPDATE OF jr, t
                """,
                (request_id, team_id),
            )
            req_row = cur.fetchone()
            if req_row is None or req_row["captain_id"] != user["user_id"] or req_row["team_status"] != "active":
                flash("Forbidden or invalid request.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))
            if req_row["status"] != "pending":
                flash("Join request already decided.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))

            if decision == "rejected":
                cur.execute(
                    "UPDATE join_requests SET status = 'rejected', decided_by = %s, decided_at = now() WHERE request_id = %s",
                    (user["user_id"], request_id),
                )
                flash("Join request rejected.", "success")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))

            cur.execute("SELECT is_active FROM users WHERE user_id = %s FOR UPDATE", (req_row["user_id"],))
            applicant = cur.fetchone()
            if applicant is None or not applicant["is_active"]:
                cur.execute("UPDATE join_requests SET status = 'rejected', decided_at = now() WHERE request_id = %s", (request_id,))
                flash("Applicant account is inactive; request auto-rejected.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))

            cur.execute(
                """
                SELECT 1 FROM team_memberships
                WHERE team_id = %s AND user_id = %s AND left_at IS NULL
                LIMIT 1
                """,
                (team_id, req_row["user_id"]),
            )
            if cur.fetchone() is not None:
                cur.execute(
                    "UPDATE join_requests SET status = 'accepted', decided_by = %s, decided_at = now() WHERE request_id = %s",
                    (user["user_id"], request_id),
                )
                flash("Player is already an active member; request marked accepted.", "success")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))

            cur.execute(
                """
                SELECT 1 FROM team_memberships tm
                JOIN teams t2 ON tm.team_id = t2.team_id
                WHERE tm.user_id = %s AND tm.left_at IS NULL AND t2.game_id = %s
                LIMIT 1
                """,
                (req_row["user_id"], req_row["game_id"]),
            )
            if cur.fetchone() is not None:
                cur.execute("UPDATE join_requests SET status = 'rejected', decided_at = now() WHERE request_id = %s", (request_id,))
                flash("Player is already on an active team for this game; request auto-rejected.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))

            cur.execute("SELECT COUNT(*) AS cnt FROM team_memberships WHERE team_id = %s AND left_at IS NULL", (team_id,))
            if cur.fetchone()["cnt"] >= req_row["team_size"]:
                flash("Team roster is full.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))

            cur.execute("INSERT INTO team_memberships (team_id, user_id) VALUES (%s, %s)", (team_id, req_row["user_id"]))
            cur.execute(
                "UPDATE join_requests SET status = 'accepted', decided_by = %s, decided_at = now() WHERE request_id = %s",
                (user["user_id"], request_id),
            )
            _reject_other_pending_join_requests_in_game(cur, req_row["user_id"], req_row["game_id"], exclude_request_id=request_id)
    flash("Join request accepted!", "success")
    return redirect(url_for("teams.team_detail_page", team_id=team_id))


@bp.route("/view/<int:team_id>/members/<int:member_user_id>/remove", methods=["POST"])
@login_required
def team_remove_member_action(team_id: int, member_user_id: int):
    user = get_current_user()
    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            _, err_resp = _lock_team_for_captain(cur, team_id, user["user_id"])
            if err_resp is not None:
                flash("Only the active captain can remove members.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))
            if member_user_id == user["user_id"]:
                flash("Captain cannot remove self; transfer captaincy or disband.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))
            if _has_active_tournament_registration(cur, team_id):
                flash("Cannot remove member during an active tournament registration.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))

            cur.execute(
                """
                UPDATE team_memberships
                SET left_at = GREATEST(clock_timestamp(), joined_at + interval '1 microsecond'),
                    leave_reason = 'removed'
                WHERE team_id = %s AND user_id = %s AND left_at IS NULL
                """,
                (team_id, member_user_id),
            )
            if cur.rowcount == 0:
                flash("Member is not on the active roster.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))
    flash("Member removed from roster.", "success")
    return redirect(url_for("teams.team_detail_page", team_id=team_id))


@bp.route("/view/<int:team_id>/captain/<int:new_captain_id>", methods=["POST"])
@login_required
def team_transfer_captain_action(team_id: int, new_captain_id: int):
    user = get_current_user()
    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            _, err_resp = _lock_team_for_captain(cur, team_id, user["user_id"])
            if err_resp is not None or new_captain_id == user["user_id"]:
                flash("Invalid captaincy transfer.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))

            cur.execute(
                """
                SELECT u.is_active FROM team_memberships tm
                JOIN users u ON u.user_id = tm.user_id
                WHERE tm.team_id = %s AND tm.user_id = %s AND tm.left_at IS NULL
                FOR UPDATE OF tm, u
                """,
                (team_id, new_captain_id),
            )
            target = cur.fetchone()
            if target is None or not target["is_active"]:
                flash("New captain must be an active member with an active account.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))

            cur.execute(
                "UPDATE teams SET captain_id = %s WHERE team_id = %s AND status = 'active'",
                (new_captain_id, team_id),
            )
    flash("Captaincy transferred.", "success")
    return redirect(url_for("teams.team_detail_page", team_id=team_id))


@bp.route("/view/<int:team_id>/disband", methods=["POST"])
@login_required
def team_disband_action(team_id: int):
    user = get_current_user()
    conn = db.get_db()
    with conn.transaction():
        with conn.cursor() as cur:
            _, err_resp = _lock_team_for_captain(cur, team_id, user["user_id"])
            if err_resp is not None:
                flash("Only the active captain can disband the team.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))
            if _has_active_tournament_registration(cur, team_id):
                flash("Cannot disband team with an active tournament registration.", "error")
                return redirect(url_for("teams.team_detail_page", team_id=team_id))

            cur.execute(
                "UPDATE teams SET status = 'disbanded', disbanded_at = now() WHERE team_id = %s AND status = 'active'",
                (team_id,),
            )
            cur.execute(
                """
                UPDATE team_memberships
                SET left_at = GREATEST(clock_timestamp(), joined_at + interval '1 microsecond'),
                    leave_reason = 'team_disbanded'
                WHERE team_id = %s AND left_at IS NULL
                """,
                (team_id,),
            )
            cur.execute(
                "UPDATE join_requests SET status = 'rejected', decided_at = now() WHERE team_id = %s AND status = 'pending'",
                (team_id,),
            )
    flash("Team disbanded.", "success")
    return redirect(url_for("teams.team_detail_page", team_id=team_id))