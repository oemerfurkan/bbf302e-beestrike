"""TypedDict return shapes for the Flask-free Teams & Games System package."""

from __future__ import annotations

from datetime import datetime
from typing import TypedDict


class GameRow(TypedDict):
    game_id: int
    name: str
    genre: str | None
    team_size: int
    created_at: datetime


class TeamSummaryRow(TypedDict):
    team_id: int
    team_name: str
    tag: str
    game_id: int
    game_name: str
    captain_id: int
    captain_username: str
    captain_gamertag: str | None
    current_roster_size: int
    max_roster_size: int
    status: str
    created_at: datetime
    disbanded_at: datetime | None


class TeamDetailRow(TypedDict):
    team_id: int
    name: str
    tag: str
    status: str
    captain_id: int
    captain_username: str
    captain_gamertag: str | None
    created_at: datetime
    disbanded_at: datetime | None
    game_id: int
    game_name: str
    max_roster_size: int


class TeamRosterSnapshot(TypedDict):
    team_id: int
    game_id: int
    name: str
    tag: str
    captain_id: int
    status: str
    active_roster_size: int
    required_team_size: int


class RosterMemberRow(TypedDict):
    membership_id: int
    user_id: int
    username: str
    gamertag: str | None
    joined_at: datetime
    left_at: datetime | None
    leave_reason: str | None
    is_captain: bool


class JoinRequestQueueRow(TypedDict):
    request_id: int
    requester_id: int
    requester_username: str
    requester_gamertag: str | None
    message: str | None
    created_at: datetime
    can_accept: bool
