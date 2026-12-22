"""Flask HTML/Jinja2 integration tests for all 14 /tournaments/* views."""

from __future__ import annotations

import pytest

from app.system import matches as matches_system
from app.system import stats as stats_system
from app.system import tournaments as tournaments_system
from tests.factories import (
    auth_headers,
    create_four_team_completed_bracket,
    create_full_team,
    create_game,
    create_session,
    create_team,
    create_user,
)


@pytest.mark.http
def test_tournaments_directory_filters_and_create_html(clean_db, client):
    org = create_user(clean_db, roles=("player", "organizer"))
    player = create_user(clean_db, roles=("player",))
    game_id = create_game(clean_db, name="Directory FPS", team_size=1)

    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    player_h = auth_headers(create_session(clean_db, player["user_id"]))

    # Guest redirects to login (302); player cannot POST /tournaments/create (403)
    guest_create = client.post("/tournaments/create", data={})
    assert guest_create.status_code == 302
    assert "/login" in guest_create.headers["Location"]
    assert (
        client.post("/tournaments/create", headers=player_h, data={}).status_code == 403
    )

    # Validation error flashes and redirects back to /tournaments
    bad_create = client.post(
        "/tournaments/create",
        headers=org_h,
        data={
            "game_id": str(game_id),
            "name": "Bad Dates UI",
            "start_date": "2026-09-10",
            "end_date": "2026-09-01",
            "max_teams": "4",
            "prize_pool": "100",
        },
        follow_redirects=True,
    )
    assert bad_create.status_code == 200
    assert "end_date cannot be before start_date" in bad_create.get_data(as_text=True)

    # Valid create redirects to detail page
    ok_create = client.post(
        "/tournaments/create",
        headers=org_h,
        data={
            "game_id": str(game_id),
            "name": "Campus Championship",
            "description": "Fall split",
            "start_date": "2026-09-01",
            "end_date": "2026-09-05",
            "max_teams": "4",
            "prize_pool": "500.00",
        },
        follow_redirects=True,
    )
    assert ok_create.status_code == 200
    html = ok_create.get_data(as_text=True)
    assert "Campus Championship" in html
    assert "created as draft" in html

    # Directory listing with valid filters and invalid filter inline error
    dir_ok = client.get(f"/tournaments?game_id={game_id}&status=draft")
    assert dir_ok.status_code == 200
    assert "Campus Championship" in dir_ok.get_data(as_text=True)

    dir_bad = client.get("/tournaments?status=invalid_status")
    assert dir_bad.status_code == 200
    assert "Invalid status filter" in dir_bad.get_data(as_text=True)


@pytest.mark.http
def test_tournaments_eligible_and_captain_detail_ux(clean_db, client):
    org = create_user(clean_db, roles=("player", "organizer"))
    outsider = create_user(clean_db, roles=("player",))
    game_id = create_game(clean_db, name="Duo Arena", team_size=2)

    full = create_full_team(clean_db, game_id=game_id, team_size=2, name="Full Duo")
    inc_captain = create_user(clean_db, roles=("player",))
    inc_team_id = create_team(
        clean_db, game_id=game_id, captain_id=inc_captain["user_id"], name="Solo Duo"
    )

    tr = tournaments_system.create_tournament(
        clean_db,
        actor_user_id=org["user_id"],
        game_id=game_id,
        name="Duo Open",
        start_date="2026-10-01",
        end_date="2026-10-04",
        max_teams=4,
        prize_pool="400.00",
    )
    tr_id = tr["tournament_id"]
    tournaments_system.open_registration(clean_db, tr_id, org["user_id"])

    full_h = auth_headers(create_session(clean_db, full["captain_id"]))
    inc_h = auth_headers(create_session(clean_db, inc_captain["user_id"]))
    out_h = auth_headers(create_session(clean_db, outsider["user_id"]))

    # Guest -> 302 to /login; non-captain team_id -> 403; missing team_id -> 404
    guest_elig = client.get("/tournaments/eligible")
    assert guest_elig.status_code == 302
    assert "/login" in guest_elig.headers["Location"]
    assert (
        client.get(
            f"/tournaments/eligible?team_id={full['team_id']}", headers=out_h
        ).status_code
        == 403
    )
    assert (
        client.get("/tournaments/eligible?team_id=999999", headers=full_h).status_code
        == 404
    )

    # Full-roster captain sees tournament with date range
    elig_ok = client.get(
        f"/tournaments/eligible?team_id={full['team_id']}", headers=full_h
    )
    assert elig_ok.status_code == 200
    elig_html = elig_ok.get_data(as_text=True)
    assert "Duo Open" in elig_html
    assert "2026-10-01 – 2026-10-04" in elig_html

    # Incomplete-roster captain sees Manage Roster warning instead of Register button on detail
    det_inc = client.get(f"/tournaments/{tr_id}", headers=inc_h)
    assert det_inc.status_code == 200
    det_inc_html = det_inc.get_data(as_text=True)
    assert "Manage Roster" in det_inc_html
    assert "Register Team" not in det_inc_html

    # Missing tournament detail -> 404
    assert client.get("/tournaments/999999").status_code == 404


@pytest.mark.http
def test_tournaments_full_html_prg_lifecycle_and_finished_captain_path(
    clean_db, client
):
    org = create_user(clean_db, roles=("player", "organizer"))
    game_id = create_game(clean_db, name="PRG League", team_size=1)

    t1 = create_full_team(clean_db, game_id=game_id, team_size=1, name="Red")
    t2 = create_full_team(clean_db, game_id=game_id, team_size=1, name="Blue")
    t3 = create_full_team(clean_db, game_id=game_id, team_size=1, name="Green")
    t4 = create_full_team(clean_db, game_id=game_id, team_size=1, name="Yellow")

    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    c1_h = auth_headers(create_session(clean_db, t1["captain_id"]))
    c2_h = auth_headers(create_session(clean_db, t2["captain_id"]))
    c3_h = auth_headers(create_session(clean_db, t3["captain_id"]))
    c4_h = auth_headers(create_session(clean_db, t4["captain_id"]))

    tr = tournaments_system.create_tournament(
        clean_db,
        actor_user_id=org["user_id"],
        game_id=game_id,
        name="PRG Cup",
        start_date="2026-11-01",
        end_date="2026-11-03",
        max_teams=4,
        prize_pool="300.00",
    )
    tr_id = tr["tournament_id"]

    # 1. Edit draft via POST /tournaments/<id>/edit
    edit_resp = client.post(
        f"/tournaments/{tr_id}/edit",
        headers=org_h,
        data={
            "game_id": str(game_id),
            "name": "PRG Cup Edited",
            "description": "Updated",
            "start_date": "2026-11-01",
            "end_date": "2026-11-04",
            "max_teams": "4",
            "prize_pool": "350.00",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    assert "PRG Cup Edited" in edit_resp.get_data(as_text=True)

    # 2. Open registration with note
    open_resp = client.post(
        f"/tournaments/{tr_id}/open",
        headers=org_h,
        data={"note": "Opening via UI"},
        follow_redirects=True,
    )
    assert open_resp.status_code == 200
    assert "Registration is now open" in open_resp.get_data(as_text=True)

    # 3. Register 4 teams via HTML POST
    for cap_h, team in ((c1_h, t1), (c2_h, t2), (c3_h, t3), (c4_h, t4)):
        reg_resp = client.post(
            f"/tournaments/{tr_id}/register",
            headers=cap_h,
            data={"team_id": str(team["team_id"])},
            follow_redirects=True,
        )
        assert reg_resp.status_code == 200
        assert "Registration submitted" in reg_resp.get_data(as_text=True)

    r1 = tournaments_system.get_team_registration(clean_db, tr_id, t1["team_id"])
    r2 = tournaments_system.get_team_registration(clean_db, tr_id, t2["team_id"])
    r3 = tournaments_system.get_team_registration(clean_db, tr_id, t3["team_id"])
    r4 = tournaments_system.get_team_registration(clean_db, tr_id, t4["team_id"])

    # 4. Withdraw r3, reject r4, approve r1 & r2, set & clear seed on r1
    w_resp = client.post(
        f"/tournaments/registrations/{r3['registration_id']}/withdraw",
        headers=c3_h,
        data={"tournament_id": str(tr_id)},
        follow_redirects=True,
    )
    assert w_resp.status_code == 200
    assert "Registration withdrawn" in w_resp.get_data(as_text=True)

    rej_resp = client.post(
        f"/tournaments/registrations/{r4['registration_id']}/reject",
        headers=org_h,
        data={"tournament_id": str(tr_id)},
        follow_redirects=True,
    )
    assert rej_resp.status_code == 200
    assert "Team registration rejected" in rej_resp.get_data(as_text=True)

    for reg in (r1, r2):
        app_resp = client.post(
            f"/tournaments/registrations/{reg['registration_id']}/approve",
            headers=org_h,
            data={"tournament_id": str(tr_id)},
            follow_redirects=True,
        )
        assert app_resp.status_code == 200
        assert "Team registration approved" in app_resp.get_data(as_text=True)

    seed_set = client.post(
        f"/tournaments/registrations/{r1['registration_id']}/seed",
        headers=org_h,
        data={"tournament_id": str(tr_id), "seed": "1"},
        follow_redirects=True,
    )
    assert seed_set.status_code == 200
    assert "Assigned Seed #1" in seed_set.get_data(as_text=True)

    seed_clr = client.post(
        f"/tournaments/registrations/{r1['registration_id']}/seed",
        headers=org_h,
        data={"tournament_id": str(tr_id), "seed": ""},
        follow_redirects=True,
    )
    assert seed_clr.status_code == 200
    assert "Seed cleared" in seed_clr.get_data(as_text=True)

    # 5. Close registration -> generate bracket -> check Regenerate data-confirm -> start -> cancel
    close_resp = client.post(
        f"/tournaments/{tr_id}/close",
        headers=org_h,
        data={"note": "Closing via UI"},
        follow_redirects=True,
    )
    assert close_resp.status_code == 200
    assert "Registrations closed" in close_resp.get_data(as_text=True)

    matches_system.generate_bracket(clean_db, tr_id, org["user_id"], best_of=1)
    closed_detail = client.get(f"/tournaments/{tr_id}", headers=org_h)
    assert "Regenerate Bracket" in closed_detail.get_data(as_text=True)
    assert "data-confirm=" in closed_detail.get_data(as_text=True)

    start_resp = client.post(
        f"/tournaments/{tr_id}/start",
        headers=org_h,
        data={"note": "Starting via UI"},
        follow_redirects=True,
    )
    assert start_resp.status_code == 200
    assert "Tournament is now LIVE" in start_resp.get_data(as_text=True)

    cancel_resp = client.post(
        f"/tournaments/{tr_id}/cancel",
        headers=org_h,
        data={"note": "Cancelling via UI"},
        follow_redirects=True,
    )
    assert cancel_resp.status_code == 200
    assert "Tournament cancelled" in cancel_resp.get_data(as_text=True)

    # 6. Finished tournament still shows "View My Team's Path" for approved captain
    players = [create_user(clean_db) for _ in range(4)]
    fin_teams = [
        create_team(clean_db, game_id=game_id, captain_id=p["user_id"])
        for p in players
    ]
    fin_tr_id = create_four_team_completed_bracket(
        clean_db,
        game_id=game_id,
        organizer_id=org["user_id"],
        team_ids=fin_teams,
        tournament_name="Finished Path Cup",
    )
    with clean_db.cursor() as cur:
        for tid in fin_teams:
            cur.execute(
                """
                INSERT INTO registrations (tournament_id, team_id, status, decided_by, decided_at)
                VALUES (%s, %s, 'approved', %s, now())
                """,
                (fin_tr_id, tid, org["user_id"]),
            )
    stats_system.finish_tournament_and_record_placements(
        clean_db, fin_tr_id, org["user_id"]
    )
    p0_h = auth_headers(create_session(clean_db, players[0]["user_id"]))
    fin_detail = client.get(f"/tournaments/{fin_tr_id}", headers=p0_h)
    assert fin_detail.status_code == 200
    assert "View My Team&#39;s Path" in fin_detail.get_data(as_text=True) or "View My Team's Path" in fin_detail.get_data(as_text=True)
