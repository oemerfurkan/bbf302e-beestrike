"""System integration tests for player career stats & roster-date rule (FR-005, BS-008)."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.system.core.errors import NotFoundError
from app.system.stats import (
    finish_tournament_and_record_placements,
    get_player_stats,
    get_player_tournament_history,
)
from tests.factories import (
    add_team_member,
    create_game,
    create_match,
    create_team,
    create_tournament,
    create_user,
)


@pytest.mark.system
def test_player_stats_enforces_roster_date_window_and_excludes_byes(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    captain = create_user(db_conn)
    target = create_user(db_conn, gamertag="ClutchHero", country_code="TR")
    opp_cap = create_user(db_conn)
    game_id = create_game(db_conn, team_size=5)

    team_id = create_team(
        db_conn,
        game_id=game_id,
        captain_id=captain["user_id"],
        joined_at=datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc),
    )
    opp_id = create_team(
        db_conn,
        game_id=game_id,
        captain_id=opp_cap["user_id"],
        joined_at=datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc),
    )

    # Target player was on roster ONLY during March 2026.
    add_team_member(
        db_conn,
        team_id=team_id,
        user_id=target["user_id"],
        joined_at=datetime(2026, 3, 1, 0, 0, tzinfo=timezone.utc),
        left_at=datetime(2026, 3, 31, 23, 59, tzinfo=timezone.utc),
        leave_reason="removed",
    )

    # Tournament 1 (February — BEFORE joining): must NOT count!
    tr_before = create_tournament(
        db_conn, game_id=game_id, organizer_id=org["user_id"], name="Feb Cup"
    )
    create_match(
        db_conn,
        tournament_id=tr_before,
        round_no=1,
        match_no=1,
        team1_id=team_id,
        team2_id=opp_id,
        team1_score=2,
        team2_score=0,
        winner_team_id=team_id,
        status="completed",
        completed_at=datetime(2026, 2, 15, 18, 0, tzinfo=timezone.utc),
        best_of=3,
    )

    # Tournament 2 (March — ON ROSTER): 1 completed Bo3 win + 1 bye (only win counts!).
    tr_during = create_tournament(
        db_conn,
        game_id=game_id,
        organizer_id=org["user_id"],
        name="March Cup",
        prize_pool=Decimal("100.00"),
    )
    final_id = create_match(
        db_conn,
        tournament_id=tr_during,
        round_no=2,
        match_no=1,
        team1_id=team_id,
        team2_id=opp_id,
        team1_score=2,
        team2_score=1,
        winner_team_id=team_id,
        status="completed",
        completed_at=datetime(2026, 3, 15, 18, 0, tzinfo=timezone.utc),
        best_of=3,
    )
    create_match(
        db_conn,
        tournament_id=tr_during,
        round_no=1,
        match_no=1,
        team1_id=team_id,
        winner_team_id=team_id,
        status="bye",
        next_match_id=final_id,
        next_slot=1,
    )
    finish_tournament_and_record_placements(db_conn, tr_during, org["user_id"])

    # Tournament 3 (April — AFTER leaving): must NOT count!
    tr_after = create_tournament(
        db_conn, game_id=game_id, organizer_id=org["user_id"], name="Apr Cup"
    )
    create_match(
        db_conn,
        tournament_id=tr_after,
        round_no=1,
        match_no=1,
        team1_id=team_id,
        team2_id=opp_id,
        team1_score=1,
        team2_score=2,
        winner_team_id=opp_id,
        status="completed",
        completed_at=datetime(2026, 4, 15, 18, 0, tzinfo=timezone.utc),
        best_of=3,
    )

    stats = get_player_stats(db_conn, target["user_id"])
    assert stats["gamertag"] == "ClutchHero"
    assert stats["country_code"] == "TR"
    assert stats["matches_played"] == 1
    assert stats["wins"] == 1
    assert stats["losses"] == 0
    assert stats["win_rate"] == Decimal("100.00")
    assert stats["tournaments_played"] == 1
    assert stats["best_place"] == 1
    assert stats["championships"] == 1

    history = get_player_tournament_history(db_conn, target["user_id"])
    assert len(history) == 1
    assert history[0]["tournament_name"] == "March Cup"
    assert history[0]["place_from"] == 1
    assert history[0]["prize_amount"] == Decimal("70.00")


@pytest.mark.system
def test_player_stats_missing_user_raises_not_found(db_conn):
    with pytest.raises(NotFoundError):
        get_player_stats(db_conn, -999)
    with pytest.raises(NotFoundError):
        get_player_tournament_history(db_conn, -999)
