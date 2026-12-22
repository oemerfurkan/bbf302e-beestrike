"""Shared session extraction, authentication, and RBAC helpers for all BeeStrike blueprints.

Owner:  Ömer Furkan Yürük
Spec:   docs/users.md (FR-001 to FR-004, BS-014), docs/endpoints.md

Other blueprints import ``get_current_user``, ``login_required``, ``role_required``,
``get_json_object``, and ``_error_response`` from this module.
"""

from __future__ import annotations

from functools import wraps
from typing import Any

from flask import current_app, g, jsonify, redirect, render_template, request, url_for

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

SESSION_COOKIE_NAME = "beestrike_session"


def _is_api_request() -> bool:
    """Return True when the current request targets a JSON /api/* endpoint."""
    return request.path.startswith("/api/")


def _extract_session_token() -> str | None:
    """Read raw session token from Authorization: Bearer header or session cookie."""
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    return request.cookies.get(SESSION_COOKIE_NAME)


def get_json_object() -> dict[str, Any]:
    """Parse the request JSON body as a dict, raising ValidationError if not an object."""
    raw = request.get_json(silent=True)
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValidationError("Request body must be a JSON object.")
    return raw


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
            if _is_api_request():
                return jsonify({"error": "already authenticated"}), 403
            return redirect(url_for("index"))
        return fn(*args, **kwargs)

    return wrapper


def login_required(fn):
    """Require a valid, non-expired login session (FR-001)."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        if get_current_user() is None:
            if _is_api_request():
                return jsonify({"error": "authentication required"}), 401
            next_path = (
                request.full_path.rstrip("?")
                if request.method == "GET"
                else request.path
            )
            return redirect(url_for("users.login_page", next=next_path))
        return fn(*args, **kwargs)

    return wrapper


def role_required(*required_roles: str):
    """Require an authenticated user holding at least one of ``required_roles`` (FR-002)."""

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = get_current_user()
            if user is None:
                if _is_api_request():
                    return jsonify({"error": "authentication required"}), 401
                next_path = (
                    request.full_path.rstrip("?")
                    if request.method == "GET"
                    else request.path
                )
                return redirect(url_for("users.login_page", next=next_path))
            if not any(role in user["roles"] for role in required_roles):
                if _is_api_request():
                    return jsonify({"error": "forbidden"}), 403
                return (
                    render_template(
                        "error.html",
                        status_code=403,
                        error_title="Access Denied",
                        error_message="You do not have permission to access this resource.",
                    ),
                    403,
                )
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
