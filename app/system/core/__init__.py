"""Shared domain primitives for all BeeStrike System packages.

Provides the common exception hierarchy and reusable entity existence guards.
Completely Flask-free; all database helpers take an explicit psycopg.Connection.
"""

from .errors import (
    AuthenticationError,
    AuthorizationError,
    BusinessRuleError,
    ConflictError,
    DomainError,
    NotFoundError,
    ValidationError,
)
from .guards import (
    ensure_game_exists,
    ensure_team_exists,
    ensure_tournament_exists,
    ensure_user_exists,
)

__all__ = [
    "AuthenticationError",
    "AuthorizationError",
    "BusinessRuleError",
    "ConflictError",
    "DomainError",
    "NotFoundError",
    "ValidationError",
    "ensure_game_exists",
    "ensure_team_exists",
    "ensure_tournament_exists",
    "ensure_user_exists",
]
