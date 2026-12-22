"""Shared constants and TypedDict return contracts for the Users System package.

Owner:  Ömer Furkan Yürük
Spec:   docs/users.md (BS-001 to BS-019, FR-001 to FR-017)
"""

from __future__ import annotations

from datetime import date, datetime
from typing import TypedDict

DEFAULT_SESSION_TIMEOUT_MINUTES = 30
MIN_PASSWORD_LENGTH = 8


class UserAccountRow(TypedDict):
    user_id: int
    username: str
    email: str
    is_active: bool
    created_at: datetime
    deactivated_at: datetime | None
    roles: list[str]


class SessionRow(TypedDict):
    session_id: int
    user_id: int
    created_at: datetime
    last_seen_at: datetime
    ended_at: datetime | None
    end_reason: str | None
    ip_address: str | None
    user_agent: str | None


class PlayerProfileRow(TypedDict):
    user_id: int
    username: str
    gamertag: str
    country_code: str | None
    birth_date: date | None
    bio: str | None
    updated_at: datetime


class PlayerDirectoryRow(TypedDict):
    user_id: int
    username: str
    is_active: bool
    gamertag: str | None
    country_code: str | None


class AdminUserListRow(TypedDict):
    user_id: int
    username: str
    email: str
    is_active: bool
    created_at: datetime
    deactivated_at: datetime | None
    roles: str
    is_bootstrap_admin: bool
    active_session_count: int
    active_team_count: int


class BlockedOrganizerRow(TypedDict):
    user_id: int
    username: str
    email: str
    is_active: bool
    unfinished_tournaments: int
    active_admin_count: int


class PlayerActivityRow(TypedDict):
    activity_type: str
    activity_at: datetime
    game_name: str
    team_id: int
    team_name: str
    team_tag: str
    tournament_id: int | None
    tournament_name: str | None
    match_id: int | None
    status: str
    details: str | None


class ReassignableTournamentRow(TypedDict):
    tournament_id: int
    name: str
    game_name: str
    status: str
    organizer_id: int
    organizer_username: str


class OrganizerOptionRow(TypedDict):
    user_id: int
    username: str
    email: str
