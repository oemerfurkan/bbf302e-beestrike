"""Flask HTML integration tests for all /matches/* views (issue #12 T2)."""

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


def _setup_ongoing_tournament(db, n_teams: int = 2):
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
        name="View Test Cup",
        start_date="2026-06-01",
        end_date="2026-06-10",
        max_teams=max(4, n_teams),
        prize_pool="500.00",
    )
    tr_id = tr["tournament_id"]
    tournaments_system.open_registration(db, tr_id, org["user_id"])

    caps = []
    team_ids = []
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
def test_index_redirects_to_upcoming(client):
    resp = client.get("/matches/")
    assert resp.status_code == 302
    assert "/matches/upcoming" in resp.headers["Location"]


@pytest.mark.http
def test_upcoming_view_public_and_organizer_badge(clean_db, client):
    # Public access returns 200
    resp = client.get("/matches/upcoming")
    assert resp.status_code == 200
    assert "Upcoming Matches" in resp.get_data(as_text=True)

    # Organizer sees the "Report Review Queue" link
    org = create_user(clean_db, roles=("player", "organizer"))
    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    resp_org = client.get("/matches/upcoming", headers=org_h)
    assert resp_org.status_code == 200
    assert "Report Review Queue" in resp_org.get_data(as_text=True)

    # tournament_id filter still returns 200
    resp_filt = client.get("/matches/upcoming?tournament_id=99999")
    assert resp_filt.status_code == 200


@pytest.mark.http
def test_bracket_not_found(client):
    resp = client.get("/matches/tournaments/999999")
    assert resp.status_code == 404


@pytest.mark.http
def test_bracket_view_organizer_pending_counter(clean_db, client):
    org, tr_id, team_ids, caps = _setup_ongoing_tournament(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match = bracket[0]
    t1_id = team_ids[0]

    matches_system.submit_report(
        clean_db,
        match["match_id"],
        caps[0]["user_id"],
        reporting_team_id=t1_id,
        team1_score=1,
        team2_score=0,
        winner_team_id=t1_id,
    )

    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    resp = client.get(f"/matches/tournaments/{tr_id}", headers=org_h)
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    assert "Review Reports" in html
    assert "1 pending" in html


@pytest.mark.http
def test_bracket_view_captain_pending_state(clean_db, client):
    org, tr_id, team_ids, caps = _setup_ongoing_tournament(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match = bracket[0]
    t1_id = team_ids[0]

    matches_system.submit_report(
        clean_db,
        match["match_id"],
        caps[0]["user_id"],
        reporting_team_id=t1_id,
        team1_score=1,
        team2_score=0,
        winner_team_id=t1_id,
    )

    cap_h = auth_headers(create_session(clean_db, caps[0]["user_id"]))
    resp = client.get(f"/matches/tournaments/{tr_id}", headers=cap_h)
    assert resp.status_code == 200
    assert "Report Pending Review" in resp.get_data(as_text=True)


@pytest.mark.http
def test_team_path_view(clean_db, client):
    org, tr_id, team_ids, caps = _setup_ongoing_tournament(clean_db, n_teams=2)
    resp = client.get(f"/matches/tournaments/{tr_id}/path/{team_ids[0]}")
    assert resp.status_code == 200


@pytest.mark.http
def test_needs_review_access_control(clean_db, client):
    # Unauthenticated -> redirect to login
    resp_guest = client.get("/matches/needs-review")
    assert resp_guest.status_code == 302
    assert "login" in resp_guest.headers["Location"].lower()

    # Player role -> 403
    player = create_user(clean_db)
    player_h = auth_headers(create_session(clean_db, player["user_id"]))
    assert client.get("/matches/needs-review", headers=player_h).status_code == 403

    # Organizer -> 200 (empty queue is fine)
    org = create_user(clean_db, roles=("player", "organizer"))
    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    assert client.get("/matches/needs-review", headers=org_h).status_code == 200


@pytest.mark.http
def test_needs_review_other_org_tournament_403(clean_db, client):
    org1 = create_user(clean_db, roles=("player", "organizer"))
    org2 = create_user(clean_db, roles=("player", "organizer"))
    game_id = create_game(clean_db, team_size=1)

    # Tournament status does not matter for the authorization check; leave it as a draft
    tr = tournaments_system.create_tournament(
        clean_db,
        actor_user_id=org1["user_id"],
        game_id=game_id,
        name="Org1 Cup",
        start_date="2026-06-01",
        end_date="2026-06-10",
        max_teams=4,
        prize_pool="100.00",
    )
    tr_id = tr["tournament_id"]

    org2_h = auth_headers(create_session(clean_db, org2["user_id"]))
    resp = client.get(f"/matches/needs-review?tournament_id={tr_id}", headers=org2_h)
    assert resp.status_code == 403


@pytest.mark.http
def test_generate_bracket_prg(clean_db, client):
    org = create_user(clean_db, roles=("player", "organizer"))
    game_id = create_game(clean_db, team_size=1)
    tr = tournaments_system.create_tournament(
        clean_db,
        actor_user_id=org["user_id"],
        game_id=game_id,
        name="Gen Cup",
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

    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    resp = client.post(
        f"/matches/tournaments/{tr_id}/generate",
        headers=org_h,
        data={"best_of": "1"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert f"/matches/tournaments/{tr_id}" in resp.headers["Location"]


@pytest.mark.http
def test_schedule_and_format_prg(clean_db, client):
    org, tr_id, team_ids, caps = _setup_ongoing_tournament(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match_id = bracket[0]["match_id"]
    org_h = auth_headers(create_session(clean_db, org["user_id"]))

    sched = client.post(
        f"/matches/{match_id}/schedule",
        headers=org_h,
        data={"tournament_id": str(tr_id), "scheduled_at": "2026-06-05T12:00:00Z"},
        follow_redirects=False,
    )
    assert sched.status_code == 302
    assert f"/matches/tournaments/{tr_id}" in sched.headers["Location"]

    fmt = client.post(
        f"/matches/{match_id}/format",
        headers=org_h,
        data={"tournament_id": str(tr_id), "best_of": "1"},
        follow_redirects=False,
    )
    assert fmt.status_code == 302


@pytest.mark.http
def test_enter_result_prg(clean_db, client):
    org, tr_id, team_ids, caps = _setup_ongoing_tournament(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match_id = bracket[0]["match_id"]
    t1_id = team_ids[0]
    org_h = auth_headers(create_session(clean_db, org["user_id"]))

    resp = client.post(
        f"/matches/{match_id}/result",
        headers=org_h,
        data={
            "tournament_id": str(tr_id),
            "team1_score": "1",
            "team2_score": "0",
            "winner_team_id": str(t1_id),
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert f"/matches/tournaments/{tr_id}" in resp.headers["Location"]


@pytest.mark.http
def test_submit_report_prg(clean_db, client):
    org, tr_id, team_ids, caps = _setup_ongoing_tournament(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match_id = bracket[0]["match_id"]
    t1_id = team_ids[0]
    cap_h = auth_headers(create_session(clean_db, caps[0]["user_id"]))

    resp = client.post(
        f"/matches/{match_id}/reports",
        headers=cap_h,
        data={
            "tournament_id": str(tr_id),
            "reporting_team_id": str(t1_id),
            "team1_score": "1",
            "team2_score": "0",
            "winner_team_id": str(t1_id),
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert f"/matches/tournaments/{tr_id}" in resp.headers["Location"]


@pytest.mark.http
def test_confirm_reject_return_to_review_filter(clean_db, client):
    """confirm/reject with return_to=review preserves the review_filter_id in redirect."""
    org, tr_id, team_ids, caps = _setup_ongoing_tournament(clean_db, n_teams=2)
    bracket = matches_system.get_bracket(clean_db, tr_id)
    match_id = bracket[0]["match_id"]
    t1_id = team_ids[0]
    org_h = auth_headers(create_session(clean_db, org["user_id"]))

    # Captain submits a report
    rep = matches_system.submit_report(
        clean_db,
        match_id,
        caps[0]["user_id"],
        reporting_team_id=t1_id,
        team1_score=1,
        team2_score=0,
        winner_team_id=t1_id,
    )
    report_id = rep["report_id"]

    # Reject -> should redirect to needs_review with filter preserved
    reject_resp = client.post(
        f"/matches/reports/{report_id}/reject",
        headers=org_h,
        data={
            "tournament_id": str(tr_id),
            "return_to": "review",
            "review_filter_id": str(tr_id),
        },
        follow_redirects=False,
    )
    assert reject_resp.status_code == 302
    assert f"tournament_id={tr_id}" in reject_resp.headers["Location"]

    # Captain resubmits after rejection; organizer confirms -> same filter preserved
    rep2 = matches_system.submit_report(
        clean_db,
        match_id,
        caps[0]["user_id"],
        reporting_team_id=t1_id,
        team1_score=1,
        team2_score=0,
        winner_team_id=t1_id,
    )
    confirm_resp = client.post(
        f"/matches/reports/{rep2['report_id']}/confirm",
        headers=org_h,
        data={
            "tournament_id": str(tr_id),
            "return_to": "review",
            "review_filter_id": str(tr_id),
        },
        follow_redirects=False,
    )
    assert confirm_resp.status_code == 302
    assert f"tournament_id={tr_id}" in confirm_resp.headers["Location"]
