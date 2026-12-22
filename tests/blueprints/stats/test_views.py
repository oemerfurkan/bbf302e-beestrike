"""Flask HTML/Jinja2 integration tests for /stats/* views (FR-001..FR-007)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from tests.factories import (
    auth_headers,
    create_four_team_completed_bracket,
    create_game,
    create_match,
    create_session,
    create_team,
    create_tournament,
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
    assert "Strike first." in home.get_data(as_text=True)

    rankings = client.get(f"/stats/rankings?game_id={game_id}")
    assert rankings.status_code == 200
    rankings_html = rankings.get_data(as_text=True)
    assert "Valorant UI" in rankings_html
    assert "Hive 0" in rankings_html

    history = client.get("/stats/history?status=finished")
    assert history.status_code == 200
    history_html = history.get_data(as_text=True)
    assert "Winter UI Cup" in history_html
    assert f"/tournaments/{tr_id}" in history_html
    assert f"/matches/tournaments/{tr_id}" in history_html
    assert "Reset" in history_html

    tr_page = client.get(f"/stats/tournaments/{tr_id}")
    assert tr_page.status_code == 200
    tr_html = tr_page.get_data(as_text=True)
    assert "Winter UI Cup" in tr_html
    assert "$500.00" in tr_html
    assert "$100.00" in tr_html
    assert f"/tournaments/{tr_id}" in tr_html
    assert f"/matches/tournaments/{tr_id}" in tr_html

    team_page = client.get(f"/stats/teams/{teams[0]}")
    assert team_page.status_code == 200
    team_html = team_page.get_data(as_text=True)
    assert "Hive 0" in team_html
    assert f"/teams/{teams[0]}" in team_html
    assert f"/stats/head-to-head?team1_id={teams[0]}" in team_html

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


@pytest.mark.http
def test_dashboard_scopes_ongoing_tournaments_for_organizer_vs_admin(clean_db, client):
    org1 = create_user(clean_db, roles=("player", "organizer"))
    org2 = create_user(clean_db, roles=("player", "organizer"))
    admin = create_user(clean_db, roles=("player", "admin"))
    game_id = create_game(clean_db, name="Scope Arena")

    tr1 = create_tournament(
        clean_db,
        game_id=game_id,
        organizer_id=org1["user_id"],
        name="Alpha Live Cup",
        status="ongoing",
    )
    tr2 = create_tournament(
        clean_db,
        game_id=game_id,
        organizer_id=org2["user_id"],
        name="Beta Live Cup",
        status="ongoing",
    )

    org1_token = create_session(clean_db, org1["user_id"])
    admin_token = create_session(clean_db, admin["user_id"])

    org_resp = client.get("/stats/dashboard", headers=auth_headers(org1_token))
    assert org_resp.status_code == 200
    org_html = org_resp.get_data(as_text=True)
    assert "Alpha Live Cup" in org_html
    assert "Beta Live Cup" not in org_html
    assert f"/tournaments/{tr1}" in org_html
    assert f"/matches/tournaments/{tr1}" in org_html
    assert f"/matches/needs-review?tournament_id={tr1}" in org_html

    admin_resp = client.get("/stats/dashboard", headers=auth_headers(admin_token))
    assert admin_resp.status_code == 200
    admin_html = admin_resp.get_data(as_text=True)
    assert "Alpha Live Cup" in admin_html
    assert "Beta Live Cup" in admin_html
    assert f"/tournaments/{tr2}" in admin_html


@pytest.mark.http
def test_stats_views_render_inline_errors_for_invalid_query_params(clean_db, client):
    p1 = create_user(clean_db)
    game_id = create_game(clean_db, name="Query Validation Game", team_size=1)
    team_id = create_team(clean_db, game_id=game_id, captain_id=p1["user_id"])

    bad_rank = client.get("/stats/rankings?game_id=not-an-int")
    assert bad_rank.status_code == 200
    assert "Invalid integer value" in bad_rank.get_data(as_text=True)

    missing_rank = client.get("/stats/rankings?game_id=999999")
    assert missing_rank.status_code == 404

    bad_hist_game = client.get("/stats/history?game_id=abc")
    assert bad_hist_game.status_code == 200
    assert "Invalid integer value" in bad_hist_game.get_data(as_text=True)

    bad_hist_status = client.get("/stats/history?status=ongoing")
    assert bad_hist_status.status_code == 200
    assert "finished" in bad_hist_status.get_data(as_text=True)

    bad_h2h_int = client.get("/stats/head-to-head?team1_id=xyz&team2_id=1")
    assert bad_h2h_int.status_code == 200
    assert "Invalid integer value" in bad_h2h_int.get_data(as_text=True)

    one_h2h_team = client.get(f"/stats/head-to-head?team1_id={team_id}")
    assert one_h2h_team.status_code == 200
    assert "Please select both Team 1 and Team 2" in one_h2h_team.get_data(
        as_text=True
    )

    same_h2h_team = client.get(
        f"/stats/head-to-head?team1_id={team_id}&team2_id={team_id}"
    )
    assert same_h2h_team.status_code == 200
    assert "different" in same_h2h_team.get_data(as_text=True).lower()


@pytest.mark.http
def test_finish_tournament_form_error_and_flash_flows(clean_db, client):
    player = create_user(clean_db, roles=("player",))
    org = create_user(clean_db, roles=("player", "organizer"))
    c1, c2 = create_user(clean_db), create_user(clean_db)
    game_id = create_game(clean_db, name="Finish Errors Game", team_size=1)
    t1 = create_team(clean_db, game_id=game_id, captain_id=c1["user_id"])
    t2 = create_team(clean_db, game_id=game_id, captain_id=c2["user_id"])

    tr_id = create_tournament(
        clean_db,
        game_id=game_id,
        organizer_id=org["user_id"],
        name="Unfinished Cup",
        status="ongoing",
    )
    create_match(
        clean_db,
        tournament_id=tr_id,
        round_no=1,
        match_no=1,
        team1_id=t1,
        team2_id=t2,
        status="pending",
    )

    player_token = create_session(clean_db, player["user_id"])
    org_token = create_session(clean_db, org["user_id"])

    # Non-organizer user -> 403
    player_resp = client.post(
        f"/stats/tournaments/{tr_id}/finish", headers=auth_headers(player_token)
    )
    assert player_resp.status_code == 403
    assert "Access Denied" in player_resp.get_data(as_text=True)

    # Non-existent tournament -> 404
    missing_resp = client.post(
        "/stats/tournaments/999999/finish", headers=auth_headers(org_token)
    )
    assert missing_resp.status_code == 404
    assert "Tournament Not Found" in missing_resp.get_data(as_text=True)

    # Ongoing tournament with unfinished match -> redirect + flashed error
    unfinished_resp = client.post(
        f"/stats/tournaments/{tr_id}/finish",
        headers=auth_headers(org_token),
        follow_redirects=True,
    )
    assert unfinished_resp.status_code == 200
    assert "Unfinished Cup" in unfinished_resp.get_data(as_text=True)
    assert "cannot be finished" in unfinished_resp.get_data(as_text=True).lower() or "unfinished" in unfinished_resp.get_data(as_text=True).lower() or "completed" in unfinished_resp.get_data(as_text=True).lower()
