"""System tests for ``app.system.teams.games`` (FR-001..FR-004, BS-001, BS-002)."""

from __future__ import annotations

import pytest

from app.system.core.errors import (
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.system.teams import (
    create_game,
    create_team,
    decide_join_request,
    delete_game,
    list_games,
    send_join_request,
    update_game,
)
from tests.factories import create_user


def test_games_list_create_update_delete_and_case_insensitive_uniqueness(db_conn):
    game = create_game(db_conn, name="Valorant", genre="FPS", team_size=5)
    game_id = game["game_id"]

    games = list_games(db_conn)
    assert any(g["game_id"] == game_id and g["name"] == "Valorant" for g in games)

    # BS-001: case-insensitive uniqueness on create
    with pytest.raises(ConflictError):
        create_game(db_conn, name="valorant", genre="FPS", team_size=5)

    updated = update_game(
        db_conn, game_id, name="Valorant Ranked", genre="Tactical FPS", team_size=6
    )
    assert updated["name"] == "Valorant Ranked"
    assert updated["team_size"] == 6

    # BS-001: case-insensitive uniqueness on update (excluding self)
    other = create_game(db_conn, name="Apex Legends", genre="BR", team_size=3)
    with pytest.raises(ConflictError):
        update_game(
            db_conn, other["game_id"], name="valorant ranked", genre="BR", team_size=3
        )

    delete_game(db_conn, other["game_id"])
    delete_game(db_conn, game_id)
    assert all(g["game_id"] != game_id for g in list_games(db_conn))

    with pytest.raises(NotFoundError):
        delete_game(db_conn, game_id)


def test_games_team_size_validation_and_bool_guard(db_conn):
    for bad_size in (0, 11, -1, True, False):
        with pytest.raises(ValidationError):
            create_game(db_conn, name=f"Game-{bad_size}", genre="FPS", team_size=bad_size)  # type: ignore[arg-type]

    for bad_name in ("", "   ", None, 123):  # type: ignore[list-item]
        with pytest.raises(ValidationError):
            create_game(db_conn, name=bad_name, genre="FPS", team_size=5)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        create_game(db_conn, name="BadGenre", genre=123, team_size=5)  # type: ignore[arg-type]


def test_update_and_delete_game_fk_and_active_tournament_guards(db_conn):
    game = create_game(db_conn, name="CS2", genre="FPS", team_size=5)
    game_id = game["game_id"]
    cap1 = create_user(db_conn)
    cap2 = create_user(db_conn)
    member1 = create_user(db_conn)
    organizer = create_user(db_conn)

    t1 = create_team(
        db_conn, actor_user_id=cap1["user_id"], game_id=game_id, name="Alpha", tag="ALP"
    )
    t2 = create_team(
        db_conn, actor_user_id=cap2["user_id"], game_id=game_id, name="Beta", tag="BET"
    )

    req = send_join_request(
        db_conn, team_id=t1["team_id"], actor_user_id=member1["user_id"]
    )
    decide_join_request(
        db_conn,
        request_id=req["request_id"],
        actor_user_id=cap1["user_id"],
        decision="accepted",
    )

    # Cannot delete game referenced by teams
    with pytest.raises(BusinessRuleError):
        delete_game(db_conn, game_id)

    # Out-of-range team_size raises ValidationError
    with pytest.raises(ValidationError):
        update_game(db_conn, game_id, name="CS2", genre="FPS", team_size=0)

    # Cannot lower team_size below largest active roster (2)
    with pytest.raises(BusinessRuleError):
        update_game(db_conn, game_id, name="CS2", genre="FPS", team_size=1)

    # BS-002: active tournament blocks team_size change
    with db_conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO tournaments (
                game_id, organizer_id, name, status, start_date, end_date, max_teams
            )
            VALUES (%s, %s, 'CS2 Open', 'registration_open', CURRENT_DATE, CURRENT_DATE + 7, 8)
            RETURNING tournament_id
            """,
            (game_id, organizer["user_id"]),
        )
        tid = cur.fetchone()["tournament_id"]
        cur.execute(
            """
            INSERT INTO registrations (tournament_id, team_id, status)
            VALUES (%s, %s, 'approved'), (%s, %s, 'approved')
            """,
            (tid, t1["team_id"], tid, t2["team_id"]),
        )

    with pytest.raises(BusinessRuleError):
        update_game(db_conn, game_id, name="CS2", genre="FPS", team_size=4)

    # Cannot delete game referenced by tournaments
    with pytest.raises(BusinessRuleError):
        delete_game(db_conn, game_id)