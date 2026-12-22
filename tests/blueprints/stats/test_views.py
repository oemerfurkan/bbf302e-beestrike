"""Flask HTML/Jinja2 integration tests for /stats/* views (FR-001..FR-007)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tests.factories import (
    auth_headers,
    create_four_team_completed_bracket,
    create_game,
    create_session,
    create_team,
    create_user,
)


@pytest.mark.http
def test_public_stats_html_pages_render_for_guests(clean_db, client):
    org = create_user(clean_db, roles=("player", "organizer"))
    players = [
        create_user(clean_db, gamertag=f"Ace{i}", country_code="TR") for i in range(4)
    ]
    game_id = create_game(clean_db, name="Valorant UI", team_size=1)
    teams = [
        create_team(
            clean_db,
            game_id=game_id,
            captain_id=p["user_id"],
            name=f"Hive {i}",
            tag=f"HV{i}",
        )
        for i, p in enumerate(players)
    ]
    tr_id = create_four_team_completed_bracket(
        clean_db,
        game_id=game_id,
        organizer_id=org["user_id"],
        team_ids=teams,
        tournament_name="Winter UI Cup",
        prize_pool=Decimal("1000.00"),
    )
    org_token = create_session(clean_db, org["user_id"])
    assert (
        client.post(
            f"/api/stats/tournaments/{tr_id}/finish", headers=auth_headers(org_token)
        ).status_code
        == 200
    )

    home = client.get("/")
    assert home.status_code == 200
    assert "BeeStrike Esports Platform" in home.get_data(as_text=True)

    rankings = client.get(f"/stats/rankings?game_id={game_id}")
    assert rankings.status_code == 200
    rankings_html = rankings.get_data(as_text=True)
    assert "Valorant UI" in rankings_html
    assert "Hive 0" in rankings_html

    history = client.get("/stats/history?status=finished")
    assert history.status_code == 200
    assert "Winter UI Cup" in history.get_data(as_text=True)

    tr_page = client.get(f"/stats/tournaments/{tr_id}")
    assert tr_page.status_code == 200
    tr_html = tr_page.get_data(as_text=True)
    assert "Winter UI Cup" in tr_html
    assert "$500.00" in tr_html
    assert "$100.00" in tr_html

    team_page = client.get(f"/stats/teams/{teams[0]}")
    assert team_page.status_code == 200
    assert "Hive 0" in team_page.get_data(as_text=True)

    players_dir = client.get("/stats/players")
    assert players_dir.status_code == 200
    assert "Ace0" in players_dir.get_data(as_text=True)

    player_page = client.get(f"/stats/players/{players[0]['user_id']}")
    assert player_page.status_code == 200
    player_html = player_page.get_data(as_text=True)
    assert "Ace0" in player_html
    assert "Winter UI Cup" in player_html

    h2h_page = client.get(
        f"/stats/head-to-head?team1_id={teams[0]}&team2_id={teams[1]}"
    )
    assert h2h_page.status_code == 200
    h2h_html = h2h_page.get_data(as_text=True)
    assert "Hive 0" in h2h_html and "Hive 1" in h2h_html
    assert "Bo5" in h2h_html

    # Missing entities return clean 404 HTML
    assert client.get("/stats/tournaments/999999").status_code == 404
    assert client.get("/stats/teams/999999").status_code == 404
    assert client.get("/stats/players/999999").status_code == 404


@pytest.mark.http
def test_dashboard_ui_enforces_rbac_html(clean_db, client):
    player = create_user(clean_db, roles=("player",))
    organizer = create_user(clean_db, roles=("player", "organizer"))
    admin = create_user(clean_db, roles=("player", "admin"))
    create_game(clean_db, name="CS2 Dashboard")

    player_token = create_session(clean_db, player["user_id"])
    org_token = create_session(clean_db, organizer["user_id"])
    admin_token = create_session(clean_db, admin["user_id"])

    guest_resp = client.get("/stats/dashboard")
    assert guest_resp.status_code == 401
    assert "Authentication Required" in guest_resp.get_data(as_text=True)

    player_resp = client.get("/stats/dashboard", headers=auth_headers(player_token))
    assert player_resp.status_code == 403
    assert "Access Denied" in player_resp.get_data(as_text=True)

    org_resp = client.get("/stats/dashboard", headers=auth_headers(org_token))
    assert org_resp.status_code == 200
    assert "CS2 Dashboard" in org_resp.get_data(as_text=True)

    admin_resp = client.get("/stats/dashboard", headers=auth_headers(admin_token))
    assert admin_resp.status_code == 200
    assert "CS2 Dashboard" in admin_resp.get_data(as_text=True)


@pytest.mark.http
def test_finish_tournament_html_form_flow_and_rbac(clean_db, client):
    org1 = create_user(clean_db, roles=("player", "organizer"))
    org2 = create_user(clean_db, roles=("player", "organizer"))
    players = [create_user(clean_db) for _ in range(4)]
    game_id = create_game(clean_db, name="LoL UI", team_size=1)
    teams = [
        create_team(
            clean_db,
            game_id=game_id,
            captain_id=p["user_id"],
            name=f"LTeam {i}",
            tag=f"LT{i}",
        )
        for i, p in enumerate(players)
    ]
    tr_id = create_four_team_completed_bracket(
        clean_db,
        game_id=game_id,
        organizer_id=org1["user_id"],
        team_ids=teams,
        tournament_name="Spring Finals UI",
        prize_pool=Decimal("200.00"),
    )

    org1_token = create_session(clean_db, org1["user_id"])
    org2_token = create_session(clean_db, org2["user_id"])

    # Guest cannot POST finish form -> 401
    assert client.post(f"/stats/tournaments/{tr_id}/finish").status_code == 401
    # Non-assigned organizer -> 403
    assert (
        client.post(
            f"/stats/tournaments/{tr_id}/finish", headers=auth_headers(org2_token)
        ).status_code
        == 403
    )

    # Assigned organizer sees the Finish form on the tournament results page
    before = client.get(f"/stats/tournaments/{tr_id}", headers=auth_headers(org1_token))
    assert before.status_code == 200
    assert "Finish Tournament" in before.get_data(as_text=True)

    # Submitting the HTML form redirects and freezes placements + history
    post_resp = client.post(
        f"/stats/tournaments/{tr_id}/finish",
        headers=auth_headers(org1_token),
        data={"note": "Closed via HTML UI"},
        follow_redirects=True,
    )
    assert post_resp.status_code == 200
    after_html = post_resp.get_data(as_text=True)
    assert "Closed via HTML UI" in after_html
    assert "$100.00" in after_html
    assert "finished" in after_html
