"""HTTP tests for the dual home page (guest landing page vs signed-in member hub)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.system.stats import finish_tournament_and_record_placements
from tests.factories import (
    auth_headers,
    create_four_team_completed_bracket,
    create_game,
    create_session,
    create_team,
    create_tournament,
    create_user,
)


@pytest.mark.http
def test_guest_home_renders_landing_page_with_live_data(clean_db, client):
    org = create_user(clean_db, roles=("player", "organizer"), gamertag="HostOrg")
    players = [create_user(clean_db, gamertag=f"Hero{i}") for i in range(4)]
    game_id = create_game(clean_db, name="Landing Cup Game", genre="FPS", team_size=5)
    team_ids = [
        create_team(
            clean_db,
            game_id=game_id,
            captain_id=p["user_id"],
            name=f"Squad {i}",
            tag=f"SQ{i}",
        )
        for i, p in enumerate(players)
    ]

    finished_id = create_four_team_completed_bracket(
        clean_db,
        game_id=game_id,
        organizer_id=org["user_id"],
        team_ids=team_ids,
        tournament_name="Winter Crown",
        prize_pool=Decimal("2000.00"),
    )
    finish_tournament_and_record_placements(clean_db, finished_id, org["user_id"])

    create_tournament(
        clean_db,
        game_id=game_id,
        organizer_id=org["user_id"],
        name="Spring Open",
        status="registration_open",
        prize_pool=Decimal("500.00"),
    )

    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    # Guest landing content is shown, member hub is not
    assert "Strike first." in html
    assert "Compete &amp; Play" not in html

    # Real database content is surfaced safely
    assert "Spring Open" in html
    assert "Winter Crown" in html
    assert "Squad 0" in html
    assert "Landing Cup Game" in html


@pytest.mark.http
def test_signed_in_home_renders_member_dashboard(clean_db, client):
    user = create_user(clean_db, roles=("player",), gamertag="MemberOne")
    token = create_session(clean_db, user["user_id"])

    resp = client.get("/", headers=auth_headers(token))
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)

    assert "Compete &amp; Play" in html
    assert "My Profile &amp; Security" in html
    assert "Strike first." not in html


@pytest.mark.http
def test_guest_home_renders_cleanly_on_empty_database(clean_db, client):
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Strike first." in html


@pytest.mark.http
def test_favicon_endpoint_serves_icon(client):
    resp = client.get("/favicon.ico")
    assert resp.status_code == 200
    assert len(resp.data) > 0


@pytest.mark.http
def test_401_error_page_on_post_only_route_omits_unsafe_post_next(clean_db, client):
    resp = client.post("/stats/tournaments/1/finish")
    assert resp.status_code == 401
    html = resp.get_data(as_text=True)
    assert "Authentication Required" in html
    assert "/stats/tournaments/1/finish" not in html
    assert 'href="/login"' in html
