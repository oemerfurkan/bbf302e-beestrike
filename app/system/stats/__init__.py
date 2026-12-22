"""Flask-free System package for statistics, rankings, placements, and history.

Owner:  Emre Erbekin
Tables: placement_tiers, placements, tournament_status_history (reads across matches, tournaments,
        teams, games, team_memberships, users, player_profiles)
Spec:   docs/stats.md (BS-001 to BS-009, FR-001 to FR-007)

Submodules:
  * types.py       — TypedDict return structures
  * placements.py  — Final placement/prize calculation & tournament completion (FR-001, FR-002)
  * history.py     — Tournament history & append-only status timeline (FR-002)
  * rankings.py    — Team rankings per game, team stats & head-to-head (FR-003, FR-004, FR-006)
  * players.py     — Player career stats & tournament history (FR-005)
  * dashboard.py   — Admin & Organizer dashboard summary (FR-007)
"""
from .dashboard import get_dashboard_summary
from .history import (
    get_tournament_status_history,
    list_tournament_history,
    record_status_change,
)
from .lookups import (
    get_tournament_header,
    list_games,
    list_ongoing_tournaments,
    list_players,
    list_teams,
)
from .placements import (
    calculate_placements,
    finish_tournament_and_record_placements,
    get_tournament_placements,
)
from .players import get_player_stats, get_player_tournament_history
from .rankings import (
    get_head_to_head,
    get_team_placement_history,
    get_team_rankings,
    get_team_stats,
)
from .types import (
    DashboardGameRow,
    HeadToHeadMatchRow,
    HeadToHeadSummary,
    PlayerStatsRow,
    PlayerTournamentHistoryRow,
    RecordedPlacement,
    TeamPlacementHistoryRow,
    TeamRankingRow,
    TeamStatsRow,
    TournamentHistoryRow,
    TournamentPlacementRow,
    TournamentStatusHistoryRow,
)

__all__ = [
    "DashboardGameRow",
    "HeadToHeadMatchRow",
    "HeadToHeadSummary",
    "PlayerStatsRow",
    "PlayerTournamentHistoryRow",
    "RecordedPlacement",
    "TeamPlacementHistoryRow",
    "TeamRankingRow",
    "TeamStatsRow",
    "TournamentHistoryRow",
    "TournamentPlacementRow",
    "TournamentStatusHistoryRow",
    "calculate_placements",
    "finish_tournament_and_record_placements",
    "get_dashboard_summary",
    "get_head_to_head",
    "get_player_stats",
    "get_player_tournament_history",
    "get_team_placement_history",
    "get_team_rankings",
    "get_team_stats",
    "get_tournament_header",
    "get_tournament_placements",
    "get_tournament_status_history",
    "list_games",
    "list_ongoing_tournaments",
    "list_players",
    "list_teams",
    "list_tournament_history",
    "record_status_change",
]
