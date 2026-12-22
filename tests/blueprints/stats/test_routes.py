"""Flask HTTP and RBAC integration tests for the /api/stats JSON API (FR-001..FR-007)."""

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
def test_dashboard_enforces_admin_or_organizer_rbac(clean_db, client):
    player = create_user(clean_db, roles=("player",))
    organizer = create_user(clean_db, roles=("player", "organizer"))
    admin = create_user(clean_db, roles=("player", "admin"))
    create_game(clean_db, name="Valorant")

    player_token = create_session(clean_db, player["user_id"])
    org_token = create_session(clean_db, organizer["user_id"])
    admin_token = create_session(clean_db, admin["user_id"])

    assert client.get("/api/stats/dashboard").status_code == 401
    assert (
        client.get(
            "/api/stats/dashboard", headers=auth_headers(player_token)
        ).status_code
        == 403
    )

    org_resp = client.get("/api/stats/dashboard", headers=auth_headers(org_token))
    assert org_resp.status_code == 200
    assert len(org_resp.get_json()["games"]) == 1

    admin_resp = client.get("/api/stats/dashboard", headers=auth_headers(admin_token))
    assert admin_resp.status_code == 200
    assert admin_resp.get_json()["games"][0]["game_name"] == "Valorant"


@pytest.mark.http
def test_finish_tournament_route_rbac_ownership_and_lifecycle(clean_db, client):
    org1 = create_user(clean_db, roles=("player", "organizer"))
    org2 = create_user(clean_db, roles=("player", "organizer"))
    players = [create_user(clean_db, roles=("player",)) for _ in range(4)]
    game_id = create_game(clean_db, team_size=1)
    teams = [
        create_team(clean_db, game_id=game_id, captain_id=p["user_id"]) for p in players
    ]
    tr_id = create_four_team_completed_bracket(
        clean_db,
        game_id=game_id,
        organizer_id=org1["user_id"],
        team_ids=teams,
        prize_pool=Decimal("100.00"),
    )

    player_token = create_session(clean_db, players[0]["user_id"])
    org1_token = create_session(clean_db, org1["user_id"])
    org2_token = create_session(clean_db, org2["user_id"])

    # Unauthenticated -> 401
    assert client.post(f"/api/stats/tournaments/{tr_id}/finish").status_code == 401
    # Player (not organizer) -> 403
    assert (
        client.post(
            f"/api/stats/tournaments/{tr_id}/finish", headers=auth_headers(player_token)
        ).status_code
        == 403
    )
    # Wrong organizer -> 403
    assert (
        client.post(
            f"/api/stats/tournaments/{tr_id}/finish", headers=auth_headers(org2_token)
        ).status_code
        == 403
    )
    # Invalid note type -> 400
    assert (
        client.post(
            f"/api/stats/tournaments/{tr_id}/finish",
            headers=auth_headers(org1_token),
            json={"note": 12345},
        ).status_code
        == 400
    )
    # Assigned organizer -> 200 and freezes placements
    ok_resp = client.post(
        f"/api/stats/tournaments/{tr_id}/finish",
        headers=auth_headers(org1_token),
        json={"note": "GG"},
    )
    assert ok_resp.status_code == 200
    assert len(ok_resp.get_json()["placements"]) == 4

    # Second finish attempt -> 409 Conflict/BusinessRuleError
    again_resp = client.post(
        f"/api/stats/tournaments/{tr_id}/finish",
        headers=auth_headers(org1_token),
    )
    assert again_resp.status_code == 409

    # Missing tournament -> 404
    assert (
        client.post(
            "/api/stats/tournaments/999999/finish", headers=auth_headers(org1_token)
        ).status_code
        == 404
    )


@pytest.mark.http
def test_public_stats_endpoints_work_for_guests_and_map_errors(clean_db, client):
    org = create_user(clean_db, roles=("player", "organizer"))
    players = [create_user(clean_db, gamertag=f"Hero{i}") for i in range(4)]
    game_id = create_game(clean_db, name="BeeStrike Cup Game", team_size=1)
    teams = [
        create_team(
            clean_db,
            game_id=game_id,
            captain_id=p["user_id"],
            name=f"Squad {i}",
            tag=f"SQ{i}",
        )
        for i, p in enumerate(players)
    ]
    tr_id = create_four_team_completed_bracket(
        clean_db,
        game_id=game_id,
        organizer_id=org["user_id"],
        team_ids=teams,
        prize_pool=Decimal("1000.00"),
    )
    org_token = create_session(clean_db, org["user_id"])
    assert (
        client.post(
            f"/api/stats/tournaments/{tr_id}/finish", headers=auth_headers(org_token)
        ).status_code
        == 200
    )

    # All read endpoints are public (no auth header):
    hist = client.get("/api/stats/tournaments/history")
    assert hist.status_code == 200
    assert len(hist.get_json()["tournaments"]) == 1

    assert (
        client.get("/api/stats/tournaments/history?status=invalid").status_code == 400
    )
    assert client.get("/api/stats/tournaments/history?game_id=abc").status_code == 400

    pls = client.get(f"/api/stats/tournaments/{tr_id}/placements")
    assert pls.status_code == 200 and len(pls.get_json()["placements"]) == 4
    assert client.get("/api/stats/tournaments/999999/placements").status_code == 404

    tl = client.get(f"/api/stats/tournaments/{tr_id}/history")
    assert tl.status_code == 200 and len(tl.get_json()["history"]) == 2
    assert client.get("/api/stats/tournaments/999999/history").status_code == 404

    ranks = client.get(f"/api/stats/games/{game_id}/rankings")
    assert ranks.status_code == 200 and len(ranks.get_json()["rankings"]) == 4
    assert client.get("/api/stats/games/999999/rankings").status_code == 404

    team_resp = client.get(f"/api/stats/teams/{teams[0]}")
    assert team_resp.status_code == 200
    assert team_resp.get_json()["stats"]["wins"] == 2
    assert len(team_resp.get_json()["placements"]) == 1
    assert client.get("/api/stats/teams/999999").status_code == 404

    player_resp = client.get(f"/api/stats/players/{players[0]['user_id']}")
    assert player_resp.status_code == 200
    assert player_resp.get_json()["stats"]["gamertag"] == "Hero0"
    assert len(player_resp.get_json()["tournaments"]) == 1
    assert client.get("/api/stats/players/999999").status_code == 404

    h2h = client.get(f"/api/stats/head-to-head?team1_id={teams[0]}&team2_id={teams[1]}")
    assert h2h.status_code == 200
    h2h_data = h2h.get_json()["head_to_head"]
    assert h2h_data["matches_played"] == 1
    assert h2h_data["matches"][0]["best_of"] == 5
    assert client.get("/api/stats/head-to-head").status_code == 400
    assert (
        client.get(
            f"/api/stats/head-to-head?team1_id={teams[0]}&team2_id={teams[0]}"
        ).status_code
        == 400
    )
    assert (
        client.get(
            f"/api/stats/head-to-head?team1_id={teams[0]}&team2_id=999999"
        ).status_code
        == 404
    )
