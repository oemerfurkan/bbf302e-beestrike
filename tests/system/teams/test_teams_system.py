"""System-level tests for the Flask-free ``app.system.teams`` package."""

from __future__ import annotations

import pytest

from app.system.core.errors import (
    AuthorizationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.system.teams import (
    create_game,
    create_team,
    decide_join_request,
    delete_game,
    disband_team,
    get_team_captain_id,
    get_team_detail,
    get_team_roster_snapshot,
    list_games,
    list_team_join_requests,
    list_teams,
    remove_member,
    send_join_request,
    transfer_captain,
    update_game,
)
from tests.factories import create_user


def test_games_crud_lifecycle(db_conn):
    game = create_game(db_conn, name="Valorant", genre="FPS", team_size=5)
    game_id = game["game_id"]

    games = list_games(db_conn)
    assert any(g["game_id"] == game_id and g["name"] == "Valorant" for g in games)

    updated = update_game(db_conn, game_id, name="Valorant Ranked", genre="Tactical FPS", team_size=5)
    assert updated["name"] == "Valorant Ranked"

    delete_game(db_conn, game_id)
    assert all(g["game_id"] != game_id for g in list_games(db_conn))


def test_team_roster_snapshot_captain_transfer_and_disband(db_conn):
    game = create_game(db_conn, name="CS2", genre="FPS", team_size=5)
    game_id = game["game_id"]
    captain = create_user(db_conn)
    member = create_user(db_conn)
    outsider = create_user(db_conn)

    team = create_team(
        db_conn,
        actor_user_id=captain["user_id"],
        game_id=game_id,
        name="Bee Strikers",
        tag="BEE",
    )
    team_id = team["team_id"]

    assert get_team_captain_id(db_conn, team_id) == captain["user_id"]

    req = send_join_request(
        db_conn,
        team_id=team_id,
        actor_user_id=member["user_id"],
        message="glhf",
    )
    pending = list_team_join_requests(db_conn, team_id=team_id, actor_user_id=captain["user_id"])
    assert any(r["request_id"] == req["request_id"] for r in pending)

    decide_join_request(
        db_conn,
        request_id=req["request_id"],
        actor_user_id=captain["user_id"],
        decision="accepted",
    )

    snapshot = get_team_roster_snapshot(db_conn, team_id)
    assert snapshot["captain_id"] == captain["user_id"]
    assert snapshot["active_roster_size"] >= 2

    with pytest.raises(AuthorizationError):
        transfer_captain(
            db_conn,
            team_id=team_id,
            actor_user_id=outsider["user_id"],
            new_captain_id=member["user_id"],
        )

    transfer_captain(
        db_conn,
        team_id=team_id,
        actor_user_id=captain["user_id"],
        new_captain_id=member["user_id"],
    )
    assert get_team_captain_id(db_conn, team_id) == member["user_id"]

    remove_member(
        db_conn,
        team_id=team_id,
        actor_user_id=member["user_id"],
        member_user_id=captain["user_id"],
    )
    _, members = get_team_detail(db_conn, team_id)
    active_ids = {m["user_id"] for m in members if m["left_at"] is None}
    assert captain["user_id"] not in active_ids

    disband_team(db_conn, team_id=team_id, actor_user_id=member["user_id"])
    teams = list_teams(db_conn, status="disbanded")
    assert any(t["team_id"] == team_id for t in teams)


def test_duplicate_join_request_and_invalid_decision_raise(db_conn):
    game = create_game(db_conn, name="Rocket League", genre="Sports", team_size=3)
    game_id = game["game_id"]
    captain = create_user(db_conn)
    player = create_user(db_conn)

    team = create_team(
        db_conn,
        actor_user_id=captain["user_id"],
        game_id=game_id,
        name="Boosted",
        tag="BST",
    )
    req = send_join_request(db_conn, team_id=team["team_id"], actor_user_id=player["user_id"])

    with pytest.raises(ConflictError):
        send_join_request(db_conn, team_id=team["team_id"], actor_user_id=player["user_id"])

    with pytest.raises(ValidationError):
        decide_join_request(
            db_conn,
            request_id=req["request_id"],
            actor_user_id=captain["user_id"],
            decision="maybe",
        )

    with pytest.raises(NotFoundError):
        get_team_captain_id(db_conn, 999999)
