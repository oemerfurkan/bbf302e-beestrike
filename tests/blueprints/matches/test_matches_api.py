"""JSON API tests for /api/matches/* (issue #12 T3).

The end-to-end tournament/bracket flow is covered in
tests/blueprints/tournaments/test_tournaments_and_matches_api.py.
These tests focus on the six endpoints not yet covered there, plus the
RBAC/400/404/409 matrix for the full 12-endpoint surface.
"""

from __future__ import annotations

import pytest

from app.system import matches as matches_system
from app.system import tournaments as tournaments_system
from tests.factories import (
    auth_headers,
    create_game,
    create_session,
    create_team,
    create_user,
)


def _setup_ongoing(db, n_teams: int = 2):
    """Return (org, tournament_id, team_ids, caps) for an ongoing tournament with bracket.

    Seeds are assigned (1, 2, …) so team_ids[0] is reliably match["team1_id"] and
    caps[0] is its captain — the bracket generation otherwise random-shuffles unseeded teams.
    """
    org = create_user(db, roles=("player", "organizer"))
    game_id = create_game(db, team_size=1)
    tr = tournaments_system.create_tournament(
        db,
        actor_user_id=org["user_id"],
        game_id=game_id,
        name="API Test Cup",
        start_date="2026-06-01",
        end_date="2026-06-10",
        max_teams=max(4, n_teams),
        prize_pool="500.00",
    )
    tr_id = tr["tournament_id"]
    tournaments_system.open_registration(db, tr_id, org["user_id"])
    caps, team_ids = [], []
    for idx in range(n_teams):
        cap = create_user(db)
        tid = create_team(db, game_id=game_id, captain_id=cap["user_id"])
        reg = tournaments_system.register_team(db, tr_id, tid, cap["user_id"])
        tournaments_system.approve_registration(db, reg["registration_id"], org["user_id"])
        # Assign explicit seeds so bracket generation is deterministic (no random shuffle)
        if idx < 2:
            tournaments_system.update_seed(db, reg["registration_id"], org["user_id"], idx + 1)
        caps.append(cap)
        team_ids.append(tid)
    tournaments_system.close_registration(db, tr_id, org["user_id"])
    matches_system.generate_bracket(db, tr_id, org["user_id"], best_of=1)
    tournaments_system.start_tournament(db, tr_id, org["user_id"])
    return org, tr_id, team_ids, caps


@pytest.mark.http
def test_public_read_endpoints(clean_db, client):
    """GET /api/matches/upcoming, /api/matches/tournaments/<id>, /path/<team_id>."""
    org, tr_id, team_ids, caps = _setup_ongoing(clean_db, n_teams=2)

    # GET /api/matches/upcoming — public, 200
    resp_up = client.get("/api/matches/upcoming")
    assert resp_up.status_code == 200
    matches = resp_up.get_json()
    assert isinstance(matches, list)
    assert any(m["tournament_id"] == tr_id for m in matches)

    # Filtered by tournament_id
    resp_filt = client.get(f"/api/matches/upcoming?tournament_id={tr_id}")
    assert resp_filt.status_code == 200
    assert all(m["tournament_id"] == tr_id for m in resp_filt.get_json())

    # GET /api/matches/tournaments/<id> — public, 200
    resp_bracket = client.get(f"/api/matches/tournaments/{tr_id}")
    assert resp_bracket.status_code == 200
    bracket = resp_bracket.get_json()
    assert len(bracket) == 1
    match_id = bracket[0]["match_id"]

    # GET /api/matches/tournaments/<id>/path/<team_id> — public, 200
    resp_path = client.get(f"/api/matches/tournaments/{tr_id}/path/{team_ids[0]}")
    assert resp_path.status_code == 200
    path = resp_path.get_json()
    assert len(path) >= 1
    assert path[0]["match_id"] == match_id

    # Unknown team -> 404
    resp_404 = client.get(f"/api/matches/tournaments/{tr_id}/path/999999")
    assert resp_404.status_code == 404


@pytest.mark.http
def test_generate_bracket_rbac(clean_db, client):
    """POST /api/matches/tournaments/<id>/generate — 401/403/201."""
    org = create_user(clean_db, roles=("player", "organizer"))
    other_org = create_user(clean_db, roles=("player", "organizer"))
    player = create_user(clean_db)
    game_id = create_game(clean_db, team_size=1)

    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    other_org_h = auth_headers(create_session(clean_db, other_org["user_id"]))
    player_h = auth_headers(create_session(clean_db, player["user_id"]))

    tr = tournaments_system.create_tournament(
        clean_db,
        actor_user_id=org["user_id"],
        game_id=game_id,
        name="RBAC Cup",
        start_date="2026-06-01",
        end_date="2026-06-10",
        max_teams=4,
        prize_pool="100.00",
    )
    tr_id = tr["tournament_id"]
    tournaments_system.open_registration(clean_db, tr_id, org["user_id"])
    for _ in range(2):
        cap = create_user(clean_db)
        tid = create_team(clean_db, game_id=game_id, captain_id=cap["user_id"])
        reg = tournaments_system.register_team(clean_db, tr_id, tid, cap["user_id"])
        tournaments_system.approve_registration(clean_db, reg["registration_id"], org["user_id"])
    tournaments_system.close_registration(clean_db, tr_id, org["user_id"])

    url = f"/api/matches/tournaments/{tr_id}/generate"
    assert client.post(url, json={"best_of": 1}).status_code == 401
    assert client.post(url, headers=player_h, json={"best_of": 1}).status_code == 403
    assert client.post(url, headers=other_org_h, json={"best_of": 1}).status_code == 403

    gen = client.post(url, headers=org_h, json={"best_of": 1})
    assert gen.status_code == 201
    assert gen.get_json()["matches_created"] == 1


@pytest.mark.http
def test_set_format_api(clean_db, client):
    """PATCH /api/matches/<id>/format — 401/400/403/200."""
    org, tr_id, team_ids, caps = _setup_ongoing(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match_id = bracket[0]["match_id"]

    other_org = create_user(clean_db, roles=("player", "organizer"))
    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    other_org_h = auth_headers(create_session(clean_db, other_org["user_id"]))

    url = f"/api/matches/{match_id}/format"

    # Auth guards
    assert client.patch(url, json={"best_of": 3}).status_code == 401
    assert client.patch(url, headers=other_org_h, json={"best_of": 3}).status_code == 403

    # Missing field -> 400
    assert client.patch(url, headers=org_h, json={}).status_code == 400

    # Valid update -> 200
    resp = client.patch(url, headers=org_h, json={"best_of": 3})
    assert resp.status_code == 200
    assert resp.get_json()["best_of"] == 3


@pytest.mark.http
def test_enter_result_api(clean_db, client):
    """PATCH /api/matches/<id>/result — 401/400/403/200."""
    org, tr_id, team_ids, caps = _setup_ongoing(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match_id = bracket[0]["match_id"]
    t1_id = team_ids[0]

    other_org = create_user(clean_db, roles=("player", "organizer"))
    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    other_org_h = auth_headers(create_session(clean_db, other_org["user_id"]))

    url = f"/api/matches/{match_id}/result"

    # Auth guards
    assert client.patch(url, json={}).status_code == 401
    assert (
        client.patch(
            url,
            headers=other_org_h,
            json={"team1_score": 1, "team2_score": 0, "winner_team_id": t1_id},
        ).status_code
        == 403
    )

    # Missing fields -> 400
    assert client.patch(url, headers=org_h, json={"team1_score": 1}).status_code == 400

    # Invalid score -> 400
    assert (
        client.patch(
            url,
            headers=org_h,
            json={"team1_score": 0, "team2_score": 0, "winner_team_id": t1_id},
        ).status_code
        == 400
    )

    # Valid result -> 200
    resp = client.patch(
        url,
        headers=org_h,
        json={"team1_score": 1, "team2_score": 0, "winner_team_id": t1_id},
    )
    assert resp.status_code == 200
    assert resp.get_json()["winner_team_id"] == t1_id


@pytest.mark.http
def test_submit_report_api_duplicate_409(clean_db, client):
    """POST /api/matches/<id>/reports — 401/403/201/409."""
    org, tr_id, team_ids, caps = _setup_ongoing(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match_id = bracket[0]["match_id"]
    t1_id = team_ids[0]

    cap0_h = auth_headers(create_session(clean_db, caps[0]["user_id"]))
    outsider = create_user(clean_db)
    outsider_h = auth_headers(create_session(clean_db, outsider["user_id"]))

    url = f"/api/matches/{match_id}/reports"
    payload = {
        "reporting_team_id": t1_id,
        "team1_score": 1,
        "team2_score": 0,
        "winner_team_id": t1_id,
    }

    # Unauthenticated -> 401
    assert client.post(url, json=payload).status_code == 401

    # Non-captain of that team -> 403
    assert client.post(url, headers=outsider_h, json=payload).status_code == 403

    # Valid first submission -> 201
    resp = client.post(url, headers=cap0_h, json=payload)
    assert resp.status_code == 201
    assert resp.get_json()["status"] == "pending"

    # Duplicate pending report from same team -> 409
    assert client.post(url, headers=cap0_h, json=payload).status_code == 409


@pytest.mark.http
def test_list_reports_api_rbac(clean_db, client):
    """GET /api/matches/<id>/reports — 401/403/200."""
    org, tr_id, team_ids, caps = _setup_ongoing(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match_id = bracket[0]["match_id"]
    t1_id = team_ids[0]

    other_org = create_user(clean_db, roles=("player", "organizer"))
    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    other_org_h = auth_headers(create_session(clean_db, other_org["user_id"]))
    cap0_h = auth_headers(create_session(clean_db, caps[0]["user_id"]))

    url = f"/api/matches/{match_id}/reports"

    # Unauthenticated -> 401
    assert client.get(url).status_code == 401
    # Non-organizer -> 403
    assert client.get(url, headers=cap0_h).status_code == 403
    # Different org -> 403
    assert client.get(url, headers=other_org_h).status_code == 403

    # Submit a report then fetch list as assigned org -> 200
    matches_system.submit_report(
        clean_db,
        match_id,
        caps[0]["user_id"],
        reporting_team_id=t1_id,
        team1_score=1,
        team2_score=0,
        winner_team_id=t1_id,
    )
    resp = client.get(url, headers=org_h)
    assert resp.status_code == 200
    reports = resp.get_json()
    assert len(reports) == 1
    assert reports[0]["reporting_team_id"] == t1_id


@pytest.mark.http
def test_reject_report_api(clean_db, client):
    """POST /api/matches/reports/<id>/reject — 401/403/200."""
    org, tr_id, team_ids, caps = _setup_ongoing(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match_id = bracket[0]["match_id"]
    t1_id = team_ids[0]

    other_org = create_user(clean_db, roles=("player", "organizer"))
    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    other_org_h = auth_headers(create_session(clean_db, other_org["user_id"]))

    rep = matches_system.submit_report(
        clean_db,
        match_id,
        caps[0]["user_id"],
        reporting_team_id=t1_id,
        team1_score=1,
        team2_score=0,
        winner_team_id=t1_id,
    )
    url = f"/api/matches/reports/{rep['report_id']}/reject"

    # Unauthenticated -> 401
    assert client.post(url).status_code == 401
    # Different org -> 403
    assert client.post(url, headers=other_org_h).status_code == 403

    # Assigned org can reject -> 200
    resp = client.post(url, headers=org_h)
    assert resp.status_code == 200
    assert resp.get_json()["status"] == "rejected"

    # Rejecting same report again -> 409
    assert client.post(url, headers=org_h).status_code == 409


@pytest.mark.http
def test_needs_review_api_filter(clean_db, client):
    """GET /api/matches/needs-review — 401/403/200 with and without tournament filter."""
    org, tr_id, team_ids, caps = _setup_ongoing(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match_id = bracket[0]["match_id"]
    t1_id = team_ids[0]

    other_org = create_user(clean_db, roles=("player", "organizer"))
    player = create_user(clean_db)
    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    other_org_h = auth_headers(create_session(clean_db, other_org["user_id"]))
    player_h = auth_headers(create_session(clean_db, player["user_id"]))

    url = "/api/matches/needs-review"

    # Auth guards
    assert client.get(url).status_code == 401
    assert client.get(url, headers=player_h).status_code == 403

    # Empty queue -> 200 with []
    assert client.get(url, headers=org_h).status_code == 200

    # Submit a report -> queue now has 1 item
    matches_system.submit_report(
        clean_db,
        match_id,
        caps[0]["user_id"],
        reporting_team_id=t1_id,
        team1_score=1,
        team2_score=0,
        winner_team_id=t1_id,
    )
    resp = client.get(url, headers=org_h)
    assert resp.status_code == 200
    assert len(resp.get_json()) == 1

    # Filter by this tournament -> still 1
    resp_filt = client.get(f"{url}?tournament_id={tr_id}", headers=org_h)
    assert resp_filt.status_code == 200
    assert len(resp_filt.get_json()) == 1

    # Other org can't see this tournament's queue via filter -> 403
    assert client.get(f"{url}?tournament_id={tr_id}", headers=other_org_h).status_code == 403
