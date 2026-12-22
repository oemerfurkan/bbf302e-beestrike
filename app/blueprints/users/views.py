"""Jinja2 HTML views and form handlers for users, auth, profiles, sessions, and admin panel.

Owner:  Ömer Furkan Yürük
Prefix: (root — registered in app/__init__.py)
Core:   app.system.users (Flask-free domain + raw SQL layer)
Spec:   docs/users.md (BS-001 to BS-019, FR-001 to FR-017), docs/endpoints.md
"""

from __future__ import annotations

from flask import (
    current_app,
    flash,
    g,
    make_response,
    redirect,
    render_template,
    request,
    url_for,
)

from app.db import get_db
from app.system import users as users_system
from app.system.core.errors import DomainError

from . import views_bp
from .routes import (
    SESSION_COOKIE_NAME,
    _extract_session_token,
    get_current_user,
)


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


def _safe_next_url(raw_next: str | None) -> str | None:
    if not raw_next:
        return None
    cleaned = raw_next.strip()
    if cleaned.startswith("/") and not cleaned.startswith("//"):
        return cleaned
    return None


def _require_admin_html():
    """Return (admin_user, None) or (None, rendered error response)."""
    user = get_current_user()
    if user is None:
        return None, _render_error(
            401,
            "Authentication Required",
            "You must sign in as an administrator to access user management.",
        )
    if "admin" not in user["roles"]:
        return None, _render_error(
            403,
            "Access Denied",
            "Administrator privileges ('admin' role) are required for this page.",
        )
    return user, None


# ---------------------------------------------------------------------------
# FR-006, FR-007, FR-008: Register, Login, Logout
# ---------------------------------------------------------------------------


@views_bp.route("/register", methods=["GET", "POST"])
def register_page():
    if get_current_user() is not None:
        flash("You are already signed in.", "info")
        return redirect(url_for("users.profile_page"))

    form_data = {"username": "", "email": ""}
    if request.method == "POST":
        username = request.form.get("username", "")
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        form_data = {"username": username, "email": email}

        if confirm_password and password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("users/register.html", form_data=form_data), 400

        try:
            user = users_system.register_user(
                get_db(),
                username=username,
                email=email,
                password=password,
            )
        except DomainError as exc:
            flash(str(exc), "error")
            return render_template("users/register.html", form_data=form_data), 400

        flash(
            f"Account '{user['username']}' created! Sign in with your new credentials.",
            "success",
        )
        return redirect(url_for("users.login_page"))

    return render_template("users/register.html", form_data=form_data)


@views_bp.route("/login", methods=["GET", "POST"])
def login_page():
    if get_current_user() is not None:
        flash("You are already signed in.", "info")
        return redirect(url_for("users.profile_page"))

    next_url = _safe_next_url(request.args.get("next") or request.form.get("next"))
    username = ""

    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        try:
            result = users_system.login_user(
                get_db(),
                username=username,
                password=password,
                ip_address=request.remote_addr,
                user_agent=request.headers.get("User-Agent"),
            )
        except DomainError as exc:
            flash(str(exc), "error")
            return (
                render_template(
                    "users/login.html",
                    username=username,
                    next_url=next_url or "",
                ),
                401,
            )

        flash(f"Welcome back, {result['user']['username']}!", "success")
        target = next_url or url_for("users.profile_page")
        resp = make_response(redirect(target))
        resp.set_cookie(
            SESSION_COOKIE_NAME,
            result["token"],
            httponly=True,
            samesite="Lax",
        )
        return resp

    return render_template(
        "users/login.html",
        username=username,
        next_url=next_url or "",
    )


@views_bp.route("/logout", methods=["POST"])
def logout_action():
    user = get_current_user()
    if user is None:
        return redirect(url_for("users.login_page"))

    token = _extract_session_token()
    if token:
        users_system.logout_session(get_db(), token)
    g.current_user = None
    flash("You have been signed out.", "success")
    resp = make_response(redirect(url_for("index")))
    resp.delete_cookie(SESSION_COOKIE_NAME)
    return resp


# ---------------------------------------------------------------------------
# FR-001 & FR-010: Own Profile & Public Player Profile
# ---------------------------------------------------------------------------


@views_bp.route("/profile", methods=["GET", "POST"])
def profile_page():
    user = get_current_user()
    if user is None:
        return redirect(url_for("users.login_page", next=request.path))

    conn = get_db()
    if request.method == "POST":
        try:
            users_system.upsert_player_profile(
                conn,
                user_id=user["user_id"],
                gamertag=request.form.get("gamertag", ""),
                country_code=request.form.get("country_code") or None,
                birth_date=request.form.get("birth_date") or None,
                bio=request.form.get("bio") or None,
            )
        except DomainError as exc:
            flash(str(exc), "error")
        else:
            flash("Player profile saved successfully.", "success")
        return redirect(url_for("users.profile_page"))

    profile = users_system.get_player_profile(conn, user["user_id"])
    return render_template("users/profile.html", user=user, profile=profile)


@views_bp.route("/players/<int:user_id>", methods=["GET"])
def public_profile_page(user_id: int):
    profile = users_system.get_player_profile(get_db(), user_id)
    if profile is None:
        return _render_error(
            404,
            "Player Profile Not Found",
            f"No public player profile exists for user #{user_id}.",
        )
    return render_template("users/public_profile.html", profile=profile)


# ---------------------------------------------------------------------------
# FR-009 (BS-013), FR-005, FR-011: Password Change, Active Sessions & Activity
# ---------------------------------------------------------------------------


@views_bp.route("/me/password", methods=["POST"])
def change_password_action():
    user = get_current_user()
    if user is None:
        return redirect(url_for("users.login_page", next=url_for("users.profile_page")))

    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if confirm_password and new_password != confirm_password:
        flash("New password confirmation does not match.", "error")
        return redirect(url_for("users.profile_page"))

    try:
        sessions_closed = users_system.change_password(
            get_db(),
            user_id=user["user_id"],
            current_password=current_password,
            new_password=new_password,
        )
    except DomainError as exc:
        flash(str(exc), "error")
        return redirect(url_for("users.profile_page"))

    g.current_user = None
    flash(
        f"Password updated. {sessions_closed} active session(s) were closed — please sign in with your new password.",
        "success",
    )
    resp = make_response(redirect(url_for("users.login_page")))
    resp.delete_cookie(SESSION_COOKIE_NAME)
    return resp


@views_bp.route("/me/sessions", methods=["GET"])
def sessions_page():
    user = get_current_user()
    if user is None:
        return redirect(url_for("users.login_page", next=request.path))

    timeout = current_app.config.get(
        "SESSION_TIMEOUT_MINUTES", users_system.DEFAULT_SESSION_TIMEOUT_MINUTES
    )
    sessions = users_system.list_user_active_sessions(
        get_db(), user["user_id"], timeout_minutes=timeout
    )
    return render_template(
        "users/sessions.html",
        sessions=sessions,
        current_session_id=user["session_id"],
        timeout_minutes=timeout,
    )


@views_bp.route("/me/sessions/<int:session_id>/close", methods=["POST"])
def close_session_action(session_id: int):
    user = get_current_user()
    if user is None:
        return redirect(
            url_for("users.login_page", next=url_for("users.sessions_page"))
        )

    timeout = current_app.config.get(
        "SESSION_TIMEOUT_MINUTES", users_system.DEFAULT_SESSION_TIMEOUT_MINUTES
    )
    closed = users_system.close_user_session(
        get_db(), user["user_id"], session_id, timeout_minutes=timeout
    )
    if not closed:
        flash("That session is already closed or expired.", "error")
        return redirect(url_for("users.sessions_page"))

    if session_id == user["session_id"]:
        g.current_user = None
        flash("Your current session has been closed.", "success")
        resp = make_response(redirect(url_for("users.login_page")))
        resp.delete_cookie(SESSION_COOKIE_NAME)
        return resp

    flash("Session closed.", "success")
    return redirect(url_for("users.sessions_page"))


@views_bp.route("/me/activity", methods=["GET"])
def activity_page():
    user = get_current_user()
    if user is None:
        return redirect(url_for("users.login_page", next=request.path))

    rows = users_system.get_player_activity(get_db(), user["user_id"])
    return render_template("users/activity.html", activity=rows)


# ---------------------------------------------------------------------------
# FR-012..FR-017 (Q-01, Q-02): Admin User, Role & Organizer Reassignment Panel
# ---------------------------------------------------------------------------


@views_bp.route("/admin/users", methods=["GET"])
def admin_users_page():
    admin, err = _require_admin_html()
    if err is not None:
        return err

    search = (request.args.get("search") or "").strip()
    status_filter = (request.args.get("is_active") or "").strip().lower()
    is_active: bool | None = None
    if status_filter == "true":
        is_active = True
    elif status_filter == "false":
        is_active = False

    timeout = current_app.config.get(
        "SESSION_TIMEOUT_MINUTES", users_system.DEFAULT_SESSION_TIMEOUT_MINUTES
    )
    conn = get_db()
    users = users_system.list_users_for_admin(
        conn,
        search=search or None,
        is_active=is_active,
        timeout_minutes=timeout,
    )
    blocked_organizers = users_system.list_blocked_organizers(conn)
    tournaments = users_system.list_reassignable_tournaments(conn)
    organizers = users_system.list_active_organizers(conn)

    # Parse comma-separated roles string per user row for clean button rendering
    user_rows = []
    for row in users:
        role_list = [r.strip() for r in (row["roles"] or "").split(",") if r.strip()]
        user_rows.append({**dict(row), "role_list": role_list})

    return render_template(
        "users/admin_users.html",
        admin=admin,
        users=user_rows,
        blocked_organizers=blocked_organizers,
        tournaments=tournaments,
        organizers=organizers,
        search=search,
        status_filter=status_filter,
    )


@views_bp.route("/admin/users/<int:user_id>/activate", methods=["POST"])
def admin_activate_action(user_id: int):
    _, err = _require_admin_html()
    if err is not None:
        return err

    try:
        user = users_system.activate_user(get_db(), user_id)
    except DomainError as exc:
        flash(str(exc), "error")
    else:
        flash(f"User '{user['username']}' has been re-activated.", "success")
    return redirect(url_for("users.admin_users_page"))


@views_bp.route("/admin/users/<int:user_id>/deactivate", methods=["POST"])
def admin_deactivate_action(user_id: int):
    _, err = _require_admin_html()
    if err is not None:
        return err

    try:
        summary = users_system.deactivate_user(get_db(), user_id)
    except DomainError as exc:
        flash(str(exc), "error")
    else:
        flash(
            f"Deactivated '{summary['user']['username']}': "
            f"{summary['sessions_closed']} session(s) closed, "
            f"{len(summary['teams_transferred'])} team(s) transferred, "
            f"{len(summary['teams_disbanded'])} team(s) disbanded, "
            f"{summary['registrations_withdrawn']} registration(s) withdrawn, "
            f"{summary['join_requests_rejected']} join request(s) rejected.",
            "success",
        )
    return redirect(url_for("users.admin_users_page"))


@views_bp.route("/admin/users/<int:user_id>/roles/grant", methods=["POST"])
def admin_grant_role_action(user_id: int):
    admin, err = _require_admin_html()
    if err is not None:
        return err

    role_name = request.form.get("role", "")
    try:
        grant = users_system.grant_role(
            get_db(),
            target_user_id=user_id,
            role_name=role_name,
            granted_by=admin["user_id"],
        )
    except DomainError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Granted '{grant['role_name']}' role to user #{user_id}.", "success")
    return redirect(url_for("users.admin_users_page"))


@views_bp.route(
    "/admin/users/<int:user_id>/roles/<string:role_name>/revoke", methods=["POST"]
)
def admin_revoke_role_action(user_id: int, role_name: str):
    _, err = _require_admin_html()
    if err is not None:
        return err

    try:
        users_system.revoke_role(get_db(), target_user_id=user_id, role_name=role_name)
    except DomainError as exc:
        flash(str(exc), "error")
    else:
        flash(f"Revoked '{role_name}' role from user #{user_id}.", "success")
    return redirect(url_for("users.admin_users_page"))


@views_bp.route("/admin/tournaments/<int:tournament_id>/organizer", methods=["POST"])
def admin_reassign_tournament_action(tournament_id: int):
    _, err = _require_admin_html()
    if err is not None:
        return err

    raw_org_id = (request.form.get("organizer_id") or "").strip()
    try:
        new_organizer_id = int(raw_org_id)
    except ValueError:
        flash("Please select a valid organizer.", "error")
        return redirect(url_for("users.admin_users_page"))

    try:
        result = users_system.reassign_tournament_organizer(
            get_db(),
            tournament_id=tournament_id,
            new_organizer_id=new_organizer_id,
        )
    except DomainError as exc:
        flash(str(exc), "error")
    else:
        flash(
            f"Tournament '{result['name']}' reassigned to organizer '{result['organizer_username']}'.",
            "success",
        )
    return redirect(url_for("users.admin_users_page"))
