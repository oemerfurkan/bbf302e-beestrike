"""TypedDict return shapes for the Flask-free Matches & Brackets System package."""

from __future__ import annotations

from datetime import datetime
from typing import TypedDict


class BracketMatchRow(TypedDict):
    match_id: int
    round_no: int
    match_no: int
    best_of: int
    team1_id: int | None
    team1_name: str | None
    team1_seed: int | None
    team2_id: int | None
    team2_name: str | None
    team2_seed: int | None
    team1_score: int | None
    team2_score: int | None
    winner_team_id: int | None
    winner_name: str | None
    status: str
    scheduled_at: datetime | None
    completed_at: datetime | None
    next_match_id: int | None
    next_slot: int | None


class UpcomingMatchRow(TypedDict):
    match_id: int
    tournament_id: int
    tournament_name: str
    round_no: int
    match_no: int
    best_of: int
    team1_id: int | None
    team1_name: str | None
    team2_id: int | None
    team2_name: str | None
    status: str
    scheduled_at: datetime | None


class TeamPathRow(TypedDict):
    match_id: int
    round_no: int
    match_no: int
    best_of: int
    team1_name: str | None
    team2_name: str | None
    winner_name: str | None
    status: str
    team1_score: int | None
    team2_score: int | None


class MatchReportRow(TypedDict):
    report_id: int
    match_id: int
    status: str
    reported_by: int
    reported_by_username: str
    reporting_team_id: int
    reporting_team_name: str
    team1_score: int
    team2_score: int
    winner_team_id: int
    winner_team_name: str
    created_at: datetime
    reviewed_by: int | None
    reviewed_at: datetime | None


class NeedsReviewMatchRow(TypedDict):
    match_id: int
    tournament_id: int
    tournament_name: str
    round_no: int
    match_no: int
    best_of: int
    team1_name: str | None
    team2_name: str | None
    pending_reports: int
    conflict: bool
