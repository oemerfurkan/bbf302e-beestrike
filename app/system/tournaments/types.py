"""TypedDict return shapes for the Flask-free Tournaments & Registrations System package."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TypedDict


class TournamentRow(TypedDict):
    tournament_id: int
    name: str
    description: str | None
    game_id: int
    game_name: str
    organizer_id: int
    organizer_username: str
    status: str
    start_date: date
    end_date: date
    max_teams: int
    prize_pool: Decimal
    created_at: datetime


class EligibleTournamentRow(TypedDict):
    tournament_id: int
    name: str
    game_id: int
    game_name: str
    start_date: date
    end_date: date
    max_teams: int
    prize_pool: Decimal
    approved_count: int
    remaining_slots: int


class RegistrationRow(TypedDict):
    registration_id: int
    tournament_id: int
    team_id: int
    team_name: str
    team_tag: str
    status: str
    seed: int | None
    registered_at: datetime
    decided_by: int | None
    decided_at: datetime | None
    roster_size: int


class RegistrationCounts(TypedDict):
    pending: int
    approved: int
    rejected: int
    withdrawn: int
    total: int


class TournamentRegistrationsOverview(TypedDict):
    tournament_id: int
    max_teams: int
    remaining_slots: int
    counts: RegistrationCounts
    registrations: list[RegistrationRow]
