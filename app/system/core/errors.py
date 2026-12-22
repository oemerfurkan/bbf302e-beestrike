"""Shared domain exception hierarchy for the Flask-free BeeStrike System core.

Blueprints (HTTP/Jinja2 layer) catch these exceptions and translate them into
appropriate HTTP status codes or form/flash messages without coupling domain
logic to Flask.
"""

from __future__ import annotations


class DomainError(Exception):
    """Base error for all BeeStrike System (domain) rule failures."""


class ValidationError(DomainError):
    """Input violates field format, type, range, or structural constraints (HTTP 400)."""


class AuthenticationError(DomainError):
    """Credentials or session verification failed (HTTP 401)."""


class AuthorizationError(DomainError):
    """Authenticated actor lacks the role or ownership required for the action (HTTP 403)."""


class NotFoundError(DomainError):
    """Requested domain entity does not exist (HTTP 404)."""


class ConflictError(DomainError):
    """Action violates a uniqueness constraint (HTTP 409)."""


class BusinessRuleError(DomainError):
    """Action violates a domain state transition or business invariant (HTTP 409)."""
