"""System integration tests for tournament completion & frozen placements (FR-001, FR-002)."""

from __future__ import annotations

from decimal import Decimal

import psycopg
import pytest

from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    NotFoundError,
    ValidationError,
)
from app.system.stats import (
    finish_tournament_and_record_placements,
    get_tournament_placements,
    get_tournament_status_history,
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
def test_finish_tournament_records_placements_and_history_atomically(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    players = [create_user(db_conn) for _ in range(4)]
    game_id = create_game(db_conn, team_size=1)
    teams = [
        create_team(
            db_conn, game_id=game_id, captain_id=p["user_id"], name=name, tag=tag
        )
        for p, (name, tag) in zip(
            players,
            [("Alpha", "ALP"), ("Bravo", "BRV"), ("Charlie", "CHR"), ("Delta", "DLT")],
        )
    ]
    tr_id = create_four_team_completed_bracket(
        db_conn,
        game_id=game_id,
        organizer_id=org["user_id"],
        team_ids=teams,
        prize_pool=Decimal("25.05"),
    )

    recorded = finish_tournament_and_record_placements(
        db_conn, tr_id, org["user_id"], note="Final verified."
    )
    assert len(recorded) == 4

    by_team = {r["team_id"]: r for r in recorded}
    assert by_team[teams[0]]["place_from"] == 1 and by_team[teams[0]][
        "prize_amount"
    ] == Decimal("12.52")
    assert by_team[teams[1]]["place_from"] == 2 and by_team[teams[1]][
        "prize_amount"
    ] == Decimal("7.51")
    assert (by_team[teams[2]]["place_from"], by_team[teams[2]]["place_to"]) == (3, 4)
    assert by_team[teams[2]]["prize_amount"] == Decimal("2.50")
    assert by_team[teams[3]]["prize_amount"] == Decimal("2.50")

    stored = get_tournament_placements(db_conn, tr_id)
    assert [r["team_name"] for r in stored] == ["Alpha", "Bravo", "Charlie", "Delta"]

    # BCNF check: 4 teams share 3 distinct tiers (1st, 2nd, shared 3rd-4th).
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*) AS cnt FROM placement_tiers WHERE tournament_id = %s",
            (tr_id,),
        )
        assert cur.fetchone()["cnt"] == 3

    timeline = get_tournament_status_history(db_conn, tr_id)
    assert timeline[-1]["old_status"] == "ongoing"
    assert timeline[-1]["new_status"] == "finished"
    assert timeline[-1]["note"] == "Final verified."


@pytest.mark.system
def test_finish_tournament_rejects_non_assigned_organizer(db_conn):
    org1 = create_user(db_conn, roles=("player", "organizer"))
    org2 = create_user(db_conn, roles=("player", "organizer"))
    players = [create_user(db_conn) for _ in range(4)]
    game_id = create_game(db_conn, team_size=1)
    teams = [
        create_team(db_conn, game_id=game_id, captain_id=p["user_id"]) for p in players
    ]
    tr_id = create_four_team_completed_bracket(
        db_conn, game_id=game_id, organizer_id=org1["user_id"], team_ids=teams
    )

    with pytest.raises(AuthorizationError):
        finish_tournament_and_record_placements(db_conn, tr_id, org2["user_id"])

    # Status must remain unchanged and no placements recorded.
    assert get_tournament_placements(db_conn, tr_id) == []


@pytest.mark.system
def test_finish_tournament_rejects_incomplete_match_and_double_finish(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    p1, p2 = create_user(db_conn), create_user(db_conn)
    game_id = create_game(db_conn, team_size=1)
    t1 = create_team(db_conn, game_id=game_id, captain_id=p1["user_id"])
    t2 = create_team(db_conn, game_id=game_id, captain_id=p2["user_id"])
    tr_id = create_tournament(
        db_conn, game_id=game_id, organizer_id=org["user_id"], status="ongoing"
    )
    match_id = create_match(
        db_conn,
        tournament_id=tr_id,
        round_no=1,
        match_no=1,
        team1_id=t1,
        team2_id=t2,
        status="scheduled",
        best_of=3,
    )

    with pytest.raises(BusinessRuleError, match="incomplete"):
        finish_tournament_and_record_placements(db_conn, tr_id, org["user_id"])

    # Complete the final, then finish once (succeeds) and twice (fails).
    with db_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE matches
            SET team1_score = 2, team2_score = 1, winner_team_id = %s,
                status = 'completed', completed_at = now()
            WHERE match_id = %s
            """,
            (t1, match_id),
        )

    finish_tournament_and_record_placements(db_conn, tr_id, org["user_id"])
    with pytest.raises(BusinessRuleError, match="ongoing"):
        finish_tournament_and_record_placements(db_conn, tr_id, org["user_id"])


@pytest.mark.system
def test_finish_tournament_validates_existence_and_note_length(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))

    with pytest.raises(NotFoundError):
        finish_tournament_and_record_placements(db_conn, -999, org["user_id"])

    with pytest.raises(ValidationError, match="300"):
        finish_tournament_and_record_placements(
            db_conn, 1, org["user_id"], note="x" * 301
        )

    with pytest.raises(NotFoundError):
        get_tournament_placements(db_conn, -999)


@pytest.mark.system
def test_placement_tiers_and_placements_schema_enforces_bcnf_constraints(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    p1 = create_user(db_conn)
    game_id = create_game(db_conn, team_size=1)
    team_id = create_team(db_conn, game_id=game_id, captain_id=p1["user_id"])
    tr_id = create_tournament(
        db_conn, game_id=game_id, organizer_id=org["user_id"], status="finished"
    )

    # Champion tier cannot have a non-null eliminated_round.
    with pytest.raises(psycopg.errors.CheckViolation):
        with db_conn.transaction(), db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO placement_tiers
                    (tournament_id, place_from, place_to, eliminated_round, prize_amount)
                VALUES (%s, 1, 1, 2, 0)
                """,
                (tr_id,),
            )

    # Champion tier must have place_to = 1 (single champion).
    with pytest.raises(psycopg.errors.CheckViolation):
        with db_conn.transaction(), db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO placement_tiers
                    (tournament_id, place_from, place_to, eliminated_round, prize_amount)
                VALUES (%s, 1, 2, NULL, 0)
                """,
                (tr_id,),
            )

    # Non-champion tier must have a non-null eliminated_round >= 1.
    with pytest.raises(psycopg.errors.CheckViolation):
        with db_conn.transaction(), db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO placement_tiers
                    (tournament_id, place_from, place_to, eliminated_round, prize_amount)
                VALUES (%s, 2, 2, NULL, 0)
                """,
                (tr_id,),
            )

    with pytest.raises(psycopg.errors.CheckViolation):
        with db_conn.transaction(), db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO placement_tiers
                    (tournament_id, place_from, place_to, eliminated_round, prize_amount)
                VALUES (%s, 2, 2, 0, 0)
                """,
                (tr_id,),
            )

    # Team placement cannot reference a non-existent placement tier (composite FK).
    with pytest.raises(psycopg.errors.ForeignKeyViolation):
        with db_conn.transaction(), db_conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO placements (tournament_id, team_id, place_from)
                VALUES (%s, %s, 1)
                """,
                (tr_id, team_id),
            )
