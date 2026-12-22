"""System integration tests for admin & organizer dashboard summary (FR-007, BS-006)."""

from __future__ import annotations

import pytest

from app.system.stats import get_dashboard_summary
from tests.factories import create_game, create_team, create_tournament, create_user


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
