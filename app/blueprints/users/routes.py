"""Users and authentication routes.

Owner:  Ömer Furkan Yürük
Tables: users, roles, user_roles, user_sessions, player_profiles
Requirements: FR-01 to FR-07, NFR-01 to NFR-03
Complex Queries: Q-01, Q-02, Q-03

All queries are raw, parameterized SQL through app.blueprints.users.queries (no ORM).
"""
from __future__ import annotations

from functools import wraps
from typing import Any

from flask import current_app, g, jsonify, make_response, request

from . import bp, queries

SESSION_COOKIE_NAME = "beestrike_session"


# ---------------------------------------------------------------------------
# Session extraction, authentication, and RBAC helpers (FR-02, FR-05, NFR-02)
# ---------------------------------------------------------------------------


def _extract_session_token() -> str | None:
    """Read raw session token from Authorization: Bearer header or session cookie."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    return request.cookies.get(SESSION_COOKIE_NAME)


def get_current_user() -> dict[str, Any] | None:
    """Validate and touch the caller's session once per request, caching on flask.g."""
    if "current_user" not in g:
        token = _extract_session_token()
        timeout = current_app.config.get(
            "SESSION_TIMEOUT_MINUTES", queries.DEFAULT_SESSION_TIMEOUT_MINUTES
        )
        g.current_user = (
            queries.validate_and_touch_session(token, timeout_minutes=timeout)
            if token
            else None
        )
    return g.current_user


def login_required(fn):
    """Require a valid, non-expired login session."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if get_current_user() is None:
            return jsonify({"error": "authentication required"}), 401
        return fn(*args, **kwargs)

    return wrapper


def role_required(*required_roles: str):
    """Require an authenticated user holding at least one of ``required_roles``."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = get_current_user()
            if user is None:
                return jsonify({"error": "authentication required"}), 401
            if not any(role in user["roles"] for role in required_roles):
                return jsonify({"error": "forbidden"}), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def _error_response(exc: queries.UserError):
    if isinstance(exc, queries.AuthenticationError):
        status = 401
    elif isinstance(exc, queries.AuthorizationError):
        status = 403
    elif isinstance(exc, queries.NotFoundError):
        status = 404
    elif isinstance(exc, (queries.DuplicateValueError, queries.BusinessRuleError)):
        status = 409
    else:
        status = 400
    return jsonify({"error": str(exc)}), status


# ---------------------------------------------------------------------------
# FR-01 & FR-02: Registration, login, logout, current user
# ---------------------------------------------------------------------------


@bp.route("/auth/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    try:
        user = queries.register_user(
            username=data.get("username", ""),
            email=data.get("email", ""),
            password=data.get("password", ""),
        )
    except queries.UserError as exc:
        return _error_response(exc)

    return jsonify({"user": user}), 201


@bp.route("/auth/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    try:
        result = queries.login_user(
            username=data.get("username", ""),
            password=data.get("password", ""),
            ip_address=request.remote_addr,
            user_agent=request.headers.get("User-Agent"),
        )
    except queries.UserError as exc:
        return _error_response(exc)

    resp = make_response(jsonify(result), 200)
    resp.set_cookie(
        SESSION_COOKIE_NAME,
        result["token"],
        httponly=True,
        samesite="Lax",
    )
    return resp


@bp.route("/auth/logout", methods=["POST"])
def logout():
    token = _extract_session_token()
    closed = queries.logout_session(token) if token else False
    resp = make_response(jsonify({"ok": True, "session_closed": closed}), 200)
    resp.delete_cookie(SESSION_COOKIE_NAME)
    return resp


@bp.route("/auth/me", methods=["GET"])
@login_required
def auth_me():
    return jsonify({"user": get_current_user()}), 200


# ---------------------------------------------------------------------------
# FR-03: Create, edit, and view player profiles
# ---------------------------------------------------------------------------


@bp.route("/profile", methods=["GET"])
@login_required
def get_own_profile():
    user = get_current_user()
    profile = queries.get_player_profile(user["user_id"])
    if profile is None:
        return jsonify({"error": "player profile not created yet"}), 404
    return jsonify({"profile": dict(profile)}), 200


@bp.route("/profile", methods=["PUT", "POST"])
@login_required
def save_own_profile():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        profile = queries.upsert_player_profile(
            user_id=user["user_id"],
            gamertag=data.get("gamertag", ""),
            country_code=data.get("country_code"),
            birth_date=data.get("birth_date"),
            bio=data.get("bio"),
        )
    except queries.UserError as exc:
        return _error_response(exc)
    return jsonify({"profile": profile}), 200


@bp.route("/players/<int:user_id>/profile", methods=["GET"])
def get_public_profile(user_id: int):
    profile = queries.get_player_profile(user_id)
    if profile is None:
        return jsonify({"error": "player profile not found"}), 404
    return jsonify({"profile": dict(profile)}), 200


# ---------------------------------------------------------------------------
# FR-06: Change password and list / close own active sessions
# ---------------------------------------------------------------------------


@bp.route("/me/password", methods=["PATCH"])
@login_required
def update_password():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        queries.change_password(
            user_id=user["user_id"],
            current_password=data.get("current_password", ""),
            new_password=data.get("new_password", ""),
        )
    except queries.UserError as exc:
        return _error_response(exc)
    return jsonify({"ok": True}), 200


@bp.route("/me/sessions", methods=["GET"])
@login_required
def list_own_sessions():
    user = get_current_user()
    timeout = current_app.config.get(
        "SESSION_TIMEOUT_MINUTES", queries.DEFAULT_SESSION_TIMEOUT_MINUTES
    )
    sessions = queries.list_user_active_sessions(user["user_id"], timeout_minutes=timeout)
    return jsonify({"sessions": [dict(row) for row in sessions]}), 200


@bp.route("/me/sessions/<int:session_id>", methods=["DELETE"])
@login_required
def close_own_session(session_id: int):
    user = get_current_user()
    closed = queries.close_user_session(user["user_id"], session_id)
    if not closed:
        return jsonify({"error": "active session not found"}), 404
    return jsonify({"ok": True, "session_id": session_id}), 200


# ---------------------------------------------------------------------------
# FR-07 (Q-03): Player's own activity feed
# ---------------------------------------------------------------------------


@bp.route("/me/activity", methods=["GET"])
@login_required
def own_activity():
    user = get_current_user()
    rows = queries.get_player_activity(user["user_id"])
    return jsonify({"activity": [dict(row) for row in rows]}), 200


# ---------------------------------------------------------------------------
# FR-04 & FR-05 (Q-01, Q-02): Admin user/role management & tournament reassign
# ---------------------------------------------------------------------------


@bp.route("/admin/users", methods=["GET"])
@role_required("admin")
def admin_list_users():
    search = request.args.get("search")
    is_active_param = request.args.get("is_active")
    is_active: bool | None = None
    if is_active_param is not None and is_active_param != "":
        lowered = is_active_param.strip().lower()
        if lowered in ("true", "1", "yes"):
            is_active = True
        elif lowered in ("false", "0", "no"):
            is_active = False
        else:
            return jsonify({"error": "is_active must be 'true' or 'false'"}), 400

    timeout = current_app.config.get(
        "SESSION_TIMEOUT_MINUTES", queries.DEFAULT_SESSION_TIMEOUT_MINUTES
    )
    rows = queries.list_users_for_admin(
        search=search,
        is_active=is_active,
        timeout_minutes=timeout,
    )
    return jsonify({"users": [dict(row) for row in rows]}), 200


@bp.route("/admin/users/blocked", methods=["GET"])
@role_required("admin")
def admin_blocked_organizers():
    rows = queries.list_blocked_organizers()
    return jsonify({"blocked_organizers": [dict(row) for row in rows]}), 200


@bp.route("/admin/users/<int:user_id>/activate", methods=["POST"])
@role_required("admin")
def admin_activate_user(user_id: int):
    try:
        user = queries.activate_user(user_id)
    except queries.UserError as exc:
        return _error_response(exc)
    return jsonify({"user": user}), 200


@bp.route("/admin/users/<int:user_id>/deactivate", methods=["POST"])
@role_required("admin")
def admin_deactivate_user(user_id: int):
    try:
        result = queries.deactivate_user(user_id)
    except queries.UserError as exc:
        return _error_response(exc)
    return jsonify(result), 200


@bp.route("/admin/users/<int:user_id>/roles", methods=["POST"])
@role_required("admin")
def admin_grant_role(user_id: int):
    admin = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        grant = queries.grant_role(
            target_user_id=user_id,
            role_name=data.get("role", ""),
            granted_by=admin["user_id"],
        )
    except queries.UserError as exc:
        return _error_response(exc)
    return jsonify({"role_grant": grant}), 201


@bp.route("/admin/users/<int:user_id>/roles/<string:role_name>", methods=["DELETE"])
@role_required("admin")
def admin_revoke_role(user_id: int, role_name: str):
    try:
        queries.revoke_role(target_user_id=user_id, role_name=role_name)
    except queries.UserError as exc:
        return _error_response(exc)
    return jsonify({"ok": True, "user_id": user_id, "revoked_role": role_name}), 200


@bp.route("/admin/tournaments/<int:tournament_id>/organizer", methods=["PATCH"])
@role_required("admin")
def admin_reassign_tournament(tournament_id: int):
    data = request.get_json(silent=True) or {}
    new_organizer_id = data.get("organizer_id")
    if not isinstance(new_organizer_id, int):
        return jsonify({"error": "organizer_id (integer) is required"}), 400
    try:
        result = queries.reassign_tournament_organizer(
            tournament_id=tournament_id,
            new_organizer_id=new_organizer_id,
        )
    except queries.UserError as exc:
        return _error_response(exc)
    return jsonify({"tournament": result}), 200
