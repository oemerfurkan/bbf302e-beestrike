"""Public facade for the Flask-free Teams & Games System package."""

from __future__ import annotations

from .games import create_game, delete_game, list_games, update_game
from .join_requests import (
    decide_join_request,
    list_team_join_requests,
    send_join_request,
)
from .teams import (
    create_team,
    disband_team,
    get_team_captain_id,
    get_team_detail,
    get_team_roster_snapshot,
    list_teams,
    remove_member,
    transfer_captain,
)
from .types import (
    GameRow,
    JoinRequestQueueRow,
    RosterMemberRow,
    TeamDetailRow,
    TeamRosterSnapshot,
    TeamSummaryRow,
)

__all__ = [
    "GameRow",
    "JoinRequestQueueRow",
    "RosterMemberRow",
    "TeamDetailRow",
    "TeamRosterSnapshot",
    "TeamSummaryRow",
    "create_game",
    "create_team",
    "decide_join_request",
    "delete_game",
    "disband_team",
    "get_team_captain_id",
    "get_team_detail",
    "get_team_roster_snapshot",
    "list_games",
    "list_team_join_requests",
    "list_teams",
    "remove_member",
    "send_join_request",
    "transfer_captain",
    "update_game",
]
