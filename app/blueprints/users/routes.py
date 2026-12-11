"""HTTP / Flask routes and session/RBAC helpers for users and authentication.

Owner:  Ömer Furkan Yürük
Prefix: (root — registered in app/__init__.py)
Core:   app.system.users (Flask-free domain + raw SQL layer)
Spec:   docs/users.md (BS-001 to BS-019, FR-001 to FR-017)
"""
from __future__ import annotations

from functools import wraps
from typing import Any

from flask import current_app, g, jsonify, make_response, request

from app.db import get_db
from app.system import users as users_system
from app.system.core.errors import (
    AuthenticationError,
    AuthorizationError,
    BusinessRuleError,
    ConflictError,
    DomainError,
    NotFoundError,
    ValidationError,
)

from . import bp

SESSION_COOKIE_NAME = "beestrike_session"


# ---------------------------------------------------------------------------
# Session extraction, authentication, and RBAC helpers (FR-001..FR-004, BS-014)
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
            "SESSION_TIMEOUT_MINUTES", users_system.DEFAULT_SESSION_TIMEOUT_MINUTES
        )
        g.current_user = (
            users_system.validate_and_touch_session(
                get_db(), token, timeout_minutes=timeout
            )
            if token
            else None
        )
    return g.current_user


def guest_only(fn):
    """Allow access only to guests (unauthenticated callers) (FR-006, FR-007)."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if get_current_user() is not None:
            return jsonify({"error": "already authenticated"}), 403
        return fn(*args, **kwargs)

    return wrapper


def login_required(fn):
    """Require a valid, non-expired login session (FR-001)."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if get_current_user() is None:
            return jsonify({"error": "authentication required"}), 401
        return fn(*args, **kwargs)

    return wrapper


def role_required(*required_roles: str):
    """Require an authenticated user holding at least one of ``required_roles`` (FR-002)."""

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


# ---------------------------------------------------------------------------
# FR-006, FR-007, FR-008: Registration, login, logout, current user
# ---------------------------------------------------------------------------


@bp.route("/auth/register", methods=["POST"])
@guest_only
def register():
    data = request.get_json(silent=True) or {}
    try:
        user = users_system.register_user(
            get_db(),
            username=data.get("username", ""),
            email=data.get("email", ""),
            password=data.get("password", ""),
        )
    except DomainError as exc:
        return _error_response(exc)

    return jsonify({"user": user}), 201


@bp.route("/auth/login", methods=["POST"])
@guest_only
def login():
    data = request.get_json(silent=True) or {}
    try:
        result = users_system.login_user(
            get_db(),
            username=data.get("username", ""),
            password=data.get("password", ""),
            ip_address=request.remote_addr,
            user_agent=request.headers.get("User-Agent"),
        )
    except DomainError as exc:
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
@login_required
def logout():
    token = _extract_session_token()
    closed = users_system.logout_session(get_db(), token) if token else False
    g.current_user = None
    resp = make_response(jsonify({"ok": True, "session_closed": closed}), 200)
    resp.delete_cookie(SESSION_COOKIE_NAME)
    return resp


@bp.route("/auth/me", methods=["GET"])
@login_required
def auth_me():
    return jsonify({"user": get_current_user()}), 200


# ---------------------------------------------------------------------------
# FR-001 & FR-010: Create, edit, and view player profiles
# ---------------------------------------------------------------------------


@bp.route("/profile", methods=["GET"])
@login_required
def get_own_profile():
    user = get_current_user()
    profile = users_system.get_player_profile(get_db(), user["user_id"])
    if profile is None:
        return jsonify({"error": "player profile not created yet"}), 404
    return jsonify({"profile": dict(profile)}), 200


@bp.route("/profile", methods=["PUT", "POST"])
@login_required
def save_own_profile():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        profile = users_system.upsert_player_profile(
            get_db(),
            user_id=user["user_id"],
            gamertag=data.get("gamertag", ""),
            country_code=data.get("country_code"),
            birth_date=data.get("birth_date"),
            bio=data.get("bio"),
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify({"profile": profile}), 200


@bp.route("/players/<int:user_id>/profile", methods=["GET"])
def get_public_profile(user_id: int):
    profile = users_system.get_player_profile(get_db(), user_id)
    if profile is None:
        return jsonify({"error": "player profile not found"}), 404
    return jsonify({"profile": dict(profile)}), 200


# ---------------------------------------------------------------------------
# FR-009 (BS-013) & FR-005: Change password and list / close own active sessions
# ---------------------------------------------------------------------------


@bp.route("/me/password", methods=["PATCH"])
@login_required
def update_password():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        sessions_closed = users_system.change_password(
            get_db(),
            user_id=user["user_id"],
            current_password=data.get("current_password", ""),
            new_password=data.get("new_password", ""),
        )
    except DomainError as exc:
        return _error_response(exc)

    g.current_user = None
    resp = make_response(
        jsonify({"ok": True, "sessions_closed": sessions_closed}), 200
    )
    resp.delete_cookie(SESSION_COOKIE_NAME)
    return resp


@bp.route("/me/sessions", methods=["GET"])
@login_required
def list_own_sessions():
    user = get_current_user()
    timeout = current_app.config.get(
        "SESSION_TIMEOUT_MINUTES", users_system.DEFAULT_SESSION_TIMEOUT_MINUTES
    )
    sessions = users_system.list_user_active_sessions(
        get_db(), user["user_id"], timeout_minutes=timeout
    )
    return jsonify({"sessions": [dict(row) for row in sessions]}), 200


@bp.route("/me/sessions/<int:session_id>", methods=["DELETE"])
@login_required
def close_own_session(session_id: int):
    user = get_current_user()
    timeout = current_app.config.get(
        "SESSION_TIMEOUT_MINUTES", users_system.DEFAULT_SESSION_TIMEOUT_MINUTES
    )
    closed = users_system.close_user_session(
        get_db(), user["user_id"], session_id, timeout_minutes=timeout
    )
    if not closed:
        return jsonify({"error": "active session not found"}), 404

    resp = make_response(jsonify({"ok": True, "session_id": session_id}), 200)
    if session_id == user["session_id"]:
        g.current_user = None
        resp.delete_cookie(SESSION_COOKIE_NAME)
    return resp


# ---------------------------------------------------------------------------
# FR-011 (Q-03): Player's own activity feed
# ---------------------------------------------------------------------------


@bp.route("/me/activity", methods=["GET"])
@login_required
def own_activity():
    user = get_current_user()
    rows = users_system.get_player_activity(get_db(), user["user_id"])
    return jsonify({"activity": [dict(row) for row in rows]}), 200


# ---------------------------------------------------------------------------
# FR-012..FR-017 (Q-01, Q-02): Admin user/role management & tournament reassign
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
        "SESSION_TIMEOUT_MINUTES", users_system.DEFAULT_SESSION_TIMEOUT_MINUTES
    )
    rows = users_system.list_users_for_admin(
        get_db(),
        search=search,
        is_active=is_active,
        timeout_minutes=timeout,
    )
    return jsonify({"users": [dict(row) for row in rows]}), 200


@bp.route("/admin/users/blocked", methods=["GET"])
@role_required("admin")
def admin_blocked_organizers():
    rows = users_system.list_blocked_organizers(get_db())
    return jsonify({"blocked_organizers": [dict(row) for row in rows]}), 200


@bp.route("/admin/users/<int:user_id>/activate", methods=["POST"])
@role_required("admin")
def admin_activate_user(user_id: int):
    try:
        user = users_system.activate_user(get_db(), user_id)
    except DomainError as exc:
        return _error_response(exc)
    return jsonify({"user": user}), 200


@bp.route("/admin/users/<int:user_id>/deactivate", methods=["POST"])
@role_required("admin")
def admin_deactivate_user(user_id: int):
    try:
        result = users_system.deactivate_user(get_db(), user_id)
    except DomainError as exc:
        return _error_response(exc)
    return jsonify(result), 200


@bp.route("/admin/users/<int:user_id>/roles", methods=["POST"])
@role_required("admin")
def admin_grant_role(user_id: int):
    admin = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        grant = users_system.grant_role(
            get_db(),
            target_user_id=user_id,
            role_name=data.get("role", ""),
            granted_by=admin["user_id"],
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify({"role_grant": grant}), 201


@bp.route("/admin/users/<int:user_id>/roles/<string:role_name>", methods=["DELETE"])
@role_required("admin")
def admin_revoke_role(user_id: int, role_name: str):
    try:
        users_system.revoke_role(get_db(), target_user_id=user_id, role_name=role_name)
    except DomainError as exc:
        return _error_response(exc)
    return jsonify({"ok": True, "user_id": user_id, "revoked_role": role_name}), 200


@bp.route("/admin/tournaments/<int:tournament_id>/organizer", methods=["PATCH"])
@role_required("admin")
def admin_reassign_tournament(tournament_id: int):
    data = request.get_json(silent=True) or {}
    new_organizer_id = data.get("organizer_id")
    if isinstance(new_organizer_id, bool) or not isinstance(new_organizer_id, int):
        return jsonify({"error": "organizer_id (integer) is required"}), 400
    try:
        result = users_system.reassign_tournament_organizer(
            get_db(),
            tournament_id=tournament_id,
            new_organizer_id=new_organizer_id,
        )
    except DomainError as exc:
        return _error_response(exc)
    return jsonify({"tournament": result}), 200
