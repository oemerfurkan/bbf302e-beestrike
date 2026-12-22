"""Flask-free System package for users, authentication, sessions, profiles, and RBAC admin.

Owner:  Ömer Furkan Yürük
Tables: users, roles, user_roles, user_sessions, player_profiles
Spec:   docs/users.md (BS-001 to BS-019, FR-001 to FR-017)

Submodules:
  * types.py     — Constants and TypedDict return structures
  * auth.py      — Account registration, login, and password change (FR-006, FR-007, FR-009)
  * sessions.py  — Session validation/touch, logout, expiry, and role lookup (FR-003..FR-005, FR-008)
  * profiles.py  — Public player profile read and upsert (FR-010)
  * activity.py  — Unified player activity feed (FR-011, Q-03)
  * admin.py     — Admin user/role management, organizer reassignment, Q-01 & Q-02 (FR-012..FR-017)
"""

from .activity import get_player_activity
from .admin import (
    activate_user,
    deactivate_user,
    ensure_bootstrap_admins,
    grant_role,
    list_active_organizers,
    list_blocked_organizers,
    list_reassignable_tournaments,
    list_users_for_admin,
    reassign_tournament_organizer,
    revoke_role,
)
from .auth import change_password, login_user, register_user
from .profiles import (
    get_player_profile,
    list_players_directory,
    upsert_player_profile,
)
from .sessions import (
    close_user_session,
    expire_stale_sessions,
    generate_session_token,
    get_user_roles,
    hash_session_token,
    list_user_active_sessions,
    logout_session,
    validate_and_touch_session,
)
from .types import (
    DEFAULT_SESSION_TIMEOUT_MINUTES,
    MIN_PASSWORD_LENGTH,
    AdminUserListRow,
    BlockedOrganizerRow,
    OrganizerOptionRow,
    PlayerActivityRow,
    PlayerDirectoryRow,
    PlayerProfileRow,
    ReassignableTournamentRow,
    SessionRow,
    UserAccountRow,
)

__all__ = [
    "DEFAULT_SESSION_TIMEOUT_MINUTES",
    "MIN_PASSWORD_LENGTH",
    "AdminUserListRow",
    "BlockedOrganizerRow",
    "OrganizerOptionRow",
    "PlayerActivityRow",
    "PlayerDirectoryRow",
    "PlayerProfileRow",
    "ReassignableTournamentRow",
    "SessionRow",
    "UserAccountRow",
    "activate_user",
    "change_password",
    "close_user_session",
    "deactivate_user",
    "ensure_bootstrap_admins",
    "expire_stale_sessions",
    "generate_session_token",
    "get_player_activity",
    "get_player_profile",
    "get_user_roles",
    "grant_role",
    "hash_session_token",
    "list_active_organizers",
    "list_blocked_organizers",
    "list_players_directory",
    "list_reassignable_tournaments",
    "list_user_active_sessions",
    "list_users_for_admin",
    "login_user",
    "logout_session",
    "reassign_tournament_organizer",
    "register_user",
    "revoke_role",
    "upsert_player_profile",
    "validate_and_touch_session",
]
