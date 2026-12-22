"""Blueprint HTTP tests for ``/api/teams`` JSON API and ``/teams`` HTML views."""

from __future__ import annotations

from tests.factories import auth_headers, create_game, create_session, create_user


def test_public_teams_and_games_endpoints(client, clean_db):
    game_id = create_game(clean_db, name="Apex", genre="BR", team_size=3)
    captain = create_user(clean_db, roles=("player",))

    res_games = client.get("/api/teams/games")
    assert res_games.status_code == 200
    assert any(g["game_id"] == game_id for g in res_games.get_json()["games"])

    token = create_session(clean_db, captain["user_id"])
    res_create = client.post(
        "/api/teams",
        json={"game_id": game_id, "name": "Apex Preds", "tag": "APX"},
        headers=auth_headers(token),
    )
    assert res_create.status_code == 201
    team_id = res_create.get_json()["team"]["team_id"]

    res_html_list = client.get("/teams")
    assert res_html_list.status_code == 200
    assert b"Apex Preds" in res_html_list.data

    res_html_detail = client.get(f"/teams/{team_id}")
    assert res_html_detail.status_code == 200
    assert b"Apex Preds" in res_html_detail.data


def test_admin_rbac_on_games_api_and_prg_redirect(client, clean_db):
    player = create_user(clean_db, roles=("player",))
    admin = create_user(clean_db, roles=("admin",))

    player_token = create_session(clean_db, player["user_id"])
    denied = client.post(
        "/api/teams/games",
        json={"name": "Forbidden Game", "genre": "FPS", "team_size": 5},
        headers=auth_headers(player_token),
    )
    assert denied.status_code in (401, 403)

    admin_token = create_session(clean_db, admin["user_id"])
    created = client.post(
        "/api/teams/games",
        json={"name": "Allowed Game", "genre": "FPS", "team_size": 5},
        headers=auth_headers(admin_token),
    )
    assert created.status_code == 201

    form_res = client.post(
        "/teams/games/create",
        data={"name": "Form Game", "genre": "MOBA", "team_size": "5"},
        headers=auth_headers(admin_token),
        follow_redirects=False,
    )
    assert form_res.status_code in (302, 303)
