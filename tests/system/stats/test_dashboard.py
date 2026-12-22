"""System integration tests for admin & organizer dashboard summary (FR-007, BS-006)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.system.stats import (
    finish_tournament_and_record_placements,
    get_dashboard_summary,
    get_platform_overview,
    list_ongoing_tournaments,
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
def test_dashboard_summary_counts_active_teams_and_tournament_statuses_per_game(
    db_conn,
):
    org = create_user(db_conn, roles=("player", "organizer"))
    p1, p2, p3 = create_user(db_conn), create_user(db_conn), create_user(db_conn)

    g_alpha = create_game(db_conn, name="Alpha Arena", genre="MOBA", team_size=5)
    g_empty = create_game(db_conn, name="Zero League", genre="Fighting", team_size=1)

    create_team(db_conn, game_id=g_alpha, captain_id=p1["user_id"], status="active")
    create_team(db_conn, game_id=g_alpha, captain_id=p2["user_id"], status="active")
    create_team(db_conn, game_id=g_alpha, captain_id=p3["user_id"], status="disbanded")

    for status in (
        "draft",
        "registration_open",
        "registration_closed",
        "ongoing",
        "finished",
        "finished",
        "cancelled",
    ):
        create_tournament(
            db_conn, game_id=g_alpha, organizer_id=org["user_id"], status=status
        )

    rows = get_dashboard_summary(db_conn)
    assert [r["game_name"] for r in rows] == ["Alpha Arena", "Zero League"]

    alpha_row = rows[0]
    assert alpha_row["game_id"] == g_alpha
    assert alpha_row["active_teams"] == 2  # disbanded excluded
    assert alpha_row["total_tournaments"] == 7
    assert alpha_row["draft_tournaments"] == 1
    assert alpha_row["registration_open_tournaments"] == 1
    assert alpha_row["registration_closed_tournaments"] == 1
    assert alpha_row["ongoing_tournaments"] == 1
    assert alpha_row["finished_tournaments"] == 2
    assert alpha_row["cancelled_tournaments"] == 1

    empty_row = rows[1]
    assert empty_row["game_id"] == g_empty
    assert empty_row["active_teams"] == 0
    assert empty_row["total_tournaments"] == 0


@pytest.mark.system
def test_platform_overview_is_zero_on_empty_database(db_conn):
    overview = get_platform_overview(db_conn)
    assert overview["active_players"] == 0
    assert overview["active_teams"] == 0
    assert overview["games"] == 0
    assert overview["open_tournaments"] == 0
    assert overview["live_tournaments"] == 0
    assert overview["finished_tournaments"] == 0
    assert overview["matches_played"] == 0
    assert overview["prize_awarded"] == Decimal("0")


@pytest.mark.system
def test_platform_overview_counts_public_headline_figures(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"), gamertag="OrgTag")
    players = [create_user(db_conn, gamertag=f"Gamer{i}") for i in range(4)]
    create_user(db_conn, gamertag="Ghost", is_active=False)  # inactive: excluded
    create_user(db_conn)  # no player profile: excluded

    game = create_game(db_conn, name="Overview Arena", team_size=1)
    create_game(db_conn, name="Second Title", team_size=5)

    team_ids = [
        create_team(db_conn, game_id=game, captain_id=p["user_id"]) for p in players
    ]
    create_team(
        db_conn, game_id=game, captain_id=org["user_id"], status="disbanded"
    )

    finished_id = create_four_team_completed_bracket(
        db_conn,
        game_id=game,
        organizer_id=org["user_id"],
        team_ids=team_ids,
        prize_pool=Decimal("1000.00"),
    )
    finish_tournament_and_record_placements(db_conn, finished_id, org["user_id"])

    create_tournament(
        db_conn, game_id=game, organizer_id=org["user_id"], status="registration_open"
    )
    create_tournament(
        db_conn, game_id=game, organizer_id=org["user_id"], status="ongoing"
    )
    # Prize tiers of non-finished events must not count as awarded.
    create_tournament(db_conn, game_id=game, organizer_id=org["user_id"], status="draft")

    overview = get_platform_overview(db_conn)
    assert overview["active_players"] == 5  # 4 players + organizer with profile
    assert overview["active_teams"] == 4
    assert overview["games"] == 2
    assert overview["open_tournaments"] == 1
    assert overview["live_tournaments"] == 1
    assert overview["finished_tournaments"] == 1
    assert overview["matches_played"] == 3
    # 4-team bracket with 1000.00 pool: 1st (500) + 2nd (300) + 2x 3rd-4th (100 each) = 1000.00
    assert overview["prize_awarded"] == Decimal("1000.00")


@pytest.mark.system
def test_list_ongoing_tournaments_excludes_byes_and_filters_by_organizer(db_conn):
    org1 = create_user(db_conn, roles=("player", "organizer"))
    org2 = create_user(db_conn, roles=("player", "organizer"))
    players = [create_user(db_conn) for _ in range(4)]

    game_id = create_game(db_conn, name="Ongoing Arena", team_size=1)
    teams = [
        create_team(db_conn, game_id=game_id, captain_id=p["user_id"]) for p in players
    ]

    tr1 = create_tournament(
        db_conn,
        game_id=game_id,
        organizer_id=org1["user_id"],
        name="Org1 Live Cup",
        status="ongoing",
    )
    # 1 bye (excluded from total_matches), 1 completed, 1 pending -> 1 / 2
    create_match(
        db_conn,
        tournament_id=tr1,
        round_no=1,
        match_no=1,
        team1_id=teams[0],
        winner_team_id=teams[0],
        status="bye",
    )
    create_match(
        db_conn,
        tournament_id=tr1,
        round_no=1,
        match_no=2,
        team1_id=teams[1],
        team2_id=teams[2],
        team1_score=2,
        team2_score=0,
        winner_team_id=teams[1],
        status="completed",
        result_entered_by=org1["user_id"],
        best_of=3,
    )
    create_match(
        db_conn,
        tournament_id=tr1,
        round_no=2,
        match_no=1,
        team1_id=teams[0],
        team2_id=teams[1],
        status="pending",
        best_of=3,
    )

    tr2 = create_tournament(
        db_conn,
        game_id=game_id,
        organizer_id=org2["user_id"],
        name="Org2 Live Cup",
        status="ongoing",
    )
    # Non-ongoing tournaments must not appear at all.
    create_tournament(
        db_conn,
        game_id=game_id,
        organizer_id=org1["user_id"],
        name="Org1 Draft Cup",
        status="draft",
    )

    all_ongoing = list_ongoing_tournaments(db_conn)
    assert {r["tournament_id"] for r in all_ongoing} == {tr1, tr2}

    by_id = {r["tournament_id"]: r for r in all_ongoing}
    assert by_id[tr1]["total_matches"] == 2
    assert by_id[tr1]["completed_matches"] == 1
    assert by_id[tr2]["total_matches"] == 0
    assert by_id[tr2]["completed_matches"] == 0

    org1_only = list_ongoing_tournaments(db_conn, organizer_id=org1["user_id"])
    assert [r["tournament_id"] for r in org1_only] == [tr1]
    assert org1_only[0]["organizer_username"] == org1["username"]

    org2_only = list_ongoing_tournaments(db_conn, organizer_id=org2["user_id"])
    assert [r["tournament_id"] for r in org2_only] == [tr2]
