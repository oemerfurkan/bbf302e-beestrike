"""TypedDict return structures for the Flask-free Stats System package."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TypedDict


class RecordedPlacement(TypedDict):
    team_id: int
    place_from: int
    place_to: int
    eliminated_round: int | None
    prize_amount: Decimal


class TournamentPlacementRow(TypedDict):
    tournament_id: int
    team_id: int
    team_name: str
    team_tag: str
    place_from: int
    place_to: int
    eliminated_round: int | None
    prize_amount: Decimal
    recorded_at: datetime


class TournamentStatusHistoryRow(TypedDict):
    history_id: int
    tournament_id: int
    old_status: str | None
    new_status: str
    changed_by: int
    changed_by_username: str
    changed_at: datetime
    note: str | None


class TournamentHistoryRow(TypedDict):
    tournament_id: int
    tournament_name: str
    game_id: int
    game_name: str
    status: str
    start_date: date
    end_date: date
    prize_pool: Decimal
    champion_team_id: int | None
    champion_team_name: str | None
    champion_team_tag: str | None
    ended_at: datetime | None


class TeamRankingRow(TypedDict):
    rank: int
    team_id: int
    team_name: str
    team_tag: str
    team_status: str
    matches_played: int
    wins: int
    losses: int
    win_rate: Decimal


class TeamStatsRow(TypedDict):
    team_id: int
    team_name: str
    team_tag: str
    team_status: str
    game_id: int
    game_name: str
    matches_played: int
    wins: int
    losses: int
    win_rate: Decimal
    tournaments_played: int
    best_place: int | None
    championships: int
    total_prize: Decimal


class TeamPlacementHistoryRow(TypedDict):
    tournament_id: int
    tournament_name: str
    start_date: date
    end_date: date
    place_from: int
    place_to: int
    eliminated_round: int | None
    prize_amount: Decimal
    recorded_at: datetime


class PlayerStatsRow(TypedDict):
    user_id: int
    username: str
    gamertag: str | None
    country_code: str | None
    matches_played: int
    wins: int
    losses: int
    win_rate: Decimal
    tournaments_played: int
    best_place: int | None
    championships: int


class PlayerTournamentHistoryRow(TypedDict):
    tournament_id: int
    tournament_name: str
    tournament_status: str
    start_date: date
    end_date: date
    game_id: int
    game_name: str
    team_id: int
    team_name: str
    team_tag: str
    matches_played: int
    wins: int
    losses: int
    place_from: int | None
    place_to: int | None
    eliminated_round: int | None
    prize_amount: Decimal | None


class HeadToHeadMatchRow(TypedDict):
    match_id: int
    tournament_id: int
    tournament_name: str
    round_no: int
    match_no: int
    best_of: int
    team1_id: int
    team2_id: int
    team1_score: int
    team2_score: int
    winner_team_id: int
    completed_at: datetime | None


class HeadToHeadSummary(TypedDict):
    team1_id: int
    team1_name: str
    team1_tag: str
    team2_id: int
    team2_name: str
    team2_tag: str
    matches_played: int
    team1_wins: int
    team2_wins: int
    team1_total_score: int
    team2_total_score: int
    matches: list[HeadToHeadMatchRow]


class DashboardGameRow(TypedDict):
    game_id: int
    game_name: str
    genre: str | None
    team_size: int
    active_teams: int
    total_tournaments: int
    draft_tournaments: int
    registration_open_tournaments: int
    registration_closed_tournaments: int
    ongoing_tournaments: int
    finished_tournaments: int
    cancelled_tournaments: int


class PlatformOverview(TypedDict):
    active_players: int
    active_teams: int
    games: int
    open_tournaments: int
    live_tournaments: int
    finished_tournaments: int
    matches_played: int
    prize_awarded: Decimal
