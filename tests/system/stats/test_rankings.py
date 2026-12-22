"""System integration tests for rankings, team stats, and head-to-head (FR-003, FR-004, FR-006)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.system.core.errors import NotFoundError, ValidationError
from app.system.stats import (
    finish_tournament_and_record_placements,
    get_head_to_head,
    get_team_placement_history,
    get_team_rankings,
    get_team_stats,
)
from tests.factories import (
    create_four_team_completed_bracket,
    create_game,
    create_match,
    create_team,
    create_tournament,
    create_user,
)


@pytest.mark.system
def test_team_rankings_dense_rank_alphabetical_tiebreak_excludes_byes_and_shows_disbanded(
    db_conn,
):
    org = create_user(db_conn, roles=("player", "organizer"))
    players = [create_user(db_conn) for _ in range(4)]
    game_id = create_game(db_conn, team_size=1)
    t_alpha = create_team(
        db_conn,
        game_id=game_id,
        captain_id=players[0]["user_id"],
        name="Alpha",
        tag="ALP",
    )
    t_bravo = create_team(
        db_conn,
        game_id=game_id,
        captain_id=players[1]["user_id"],
        name="Bravo",
        tag="BRV",
    )
    t_charlie = create_team(
        db_conn,
        game_id=game_id,
        captain_id=players[2]["user_id"],
        name="Charlie",
        tag="CHR",
        status="disbanded",
    )
    t_delta = create_team(
        db_conn,
        game_id=game_id,
        captain_id=players[3]["user_id"],
        name="Delta",
        tag="DLT",
    )

    tr_id = create_four_team_completed_bracket(
        db_conn,
        game_id=game_id,
        organizer_id=org["user_id"],
        team_ids=[t_alpha, t_bravo, t_charlie, t_delta],
    )
    # Add a bye match for Delta in another tournament — must NOT count as a win (BS-007).
    tr2 = create_tournament(
        db_conn, game_id=game_id, organizer_id=org["user_id"], status="ongoing"
    )
    create_match(
        db_conn,
        tournament_id=tr2,
        round_no=1,
        match_no=1,
        team1_id=t_delta,
        winner_team_id=t_delta,
        status="bye",
    )

    rankings = get_team_rankings(db_conn, game_id)
    assert [
        (r["rank"], r["team_name"], r["team_status"], r["wins"], r["losses"])
        for r in rankings
    ] == [
        (1, "Alpha", "active", 2, 0),
        (2, "Bravo", "active", 1, 1),
        (3, "Charlie", "disbanded", 0, 1),
        (3, "Delta", "active", 0, 1),
    ]
    assert tr_id is not None


@pytest.mark.system
def test_team_stats_and_placement_history(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    players = [create_user(db_conn) for _ in range(5)]
    game_id = create_game(db_conn, team_size=1)
    teams = [
        create_team(db_conn, game_id=game_id, captain_id=p["user_id"])
        for p in players[:4]
    ]
    idle_team = create_team(db_conn, game_id=game_id, captain_id=players[4]["user_id"])

    tr_id = create_four_team_completed_bracket(
        db_conn,
        game_id=game_id,
        organizer_id=org["user_id"],
        team_ids=teams,
        prize_pool=Decimal("1000.00"),
    )
    finish_tournament_and_record_placements(db_conn, tr_id, org["user_id"])

    champ_stats = get_team_stats(db_conn, teams[0])
    assert champ_stats["matches_played"] == 2
    assert champ_stats["wins"] == 2
    assert champ_stats["losses"] == 0
    assert champ_stats["win_rate"] == Decimal("100.00")
    assert champ_stats["tournaments_played"] == 1
    assert champ_stats["best_place"] == 1
    assert champ_stats["championships"] == 1
    assert champ_stats["total_prize"] == Decimal("500.00")

    placements = get_team_placement_history(db_conn, teams[0])
    assert len(placements) == 1 and placements[0]["prize_amount"] == Decimal("500.00")

    idle_stats = get_team_stats(db_conn, idle_team)
    assert idle_stats["matches_played"] == 0 and idle_stats["win_rate"] == Decimal(
        "0.00"
    )
    assert idle_stats["best_place"] is None and idle_stats["total_prize"] == Decimal(
        "0.00"
    )


@pytest.mark.system
def test_head_to_head_aggregates_both_team_orders_and_excludes_incomplete(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    p1, p2 = create_user(db_conn), create_user(db_conn)
    game_id = create_game(db_conn, team_size=1)
    t1 = create_team(
        db_conn, game_id=game_id, captain_id=p1["user_id"], name="Team One", tag="ONE"
    )
    t2 = create_team(
        db_conn, game_id=game_id, captain_id=p2["user_id"], name="Team Two", tag="TWO"
    )

    tr1 = create_tournament(
        db_conn, game_id=game_id, organizer_id=org["user_id"], name="Cup 1"
    )
    tr2 = create_tournament(
        db_conn, game_id=game_id, organizer_id=org["user_id"], name="Cup 2"
    )
    tr3 = create_tournament(
        db_conn, game_id=game_id, organizer_id=org["user_id"], name="Cup 3"
    )

    # Match 1 (Bo3): t1 as team1 beats t2 (2-1)
    create_match(
        db_conn,
        tournament_id=tr1,
        round_no=1,
        match_no=1,
        team1_id=t1,
        team2_id=t2,
        team1_score=2,
        team2_score=1,
        winner_team_id=t1,
        status="completed",
        best_of=3,
    )
    # Match 2 (Bo5): reversed slots — t2 as team1 beats t1 (3-2)
    create_match(
        db_conn,
        tournament_id=tr2,
        round_no=1,
        match_no=1,
        team1_id=t2,
        team2_id=t1,
        team1_score=3,
        team2_score=2,
        winner_team_id=t2,
        status="completed",
        best_of=5,
    )
    # Match 3: scheduled (not completed) — must be excluded!
    create_match(
        db_conn,
        tournament_id=tr3,
        round_no=1,
        match_no=1,
        team1_id=t1,
        team2_id=t2,
        status="scheduled",
        best_of=3,
    )

    h2h = get_head_to_head(db_conn, t1, t2)
    assert h2h["matches_played"] == 2
    assert h2h["team1_wins"] == 1
    assert h2h["team2_wins"] == 1
    assert h2h["team1_total_score"] == 4  # 2 + 2 maps won
    assert h2h["team2_total_score"] == 4  # 1 + 3 maps won
    assert len(h2h["matches"]) == 2
    assert {m["best_of"] for m in h2h["matches"]} == {3, 5}


@pytest.mark.system
def test_rankings_team_stats_and_h2h_error_paths(db_conn):
    org = create_user(db_conn)
    game_id = create_game(db_conn)
    t1 = create_team(db_conn, game_id=game_id, captain_id=org["user_id"])

    with pytest.raises(NotFoundError):
        get_team_rankings(db_conn, -999)
    with pytest.raises(NotFoundError):
        get_team_stats(db_conn, -999)
    with pytest.raises(NotFoundError):
        get_team_placement_history(db_conn, -999)
    with pytest.raises(ValidationError):
        get_head_to_head(db_conn, t1, t1)
    with pytest.raises(NotFoundError):
        get_head_to_head(db_conn, t1, -999)
