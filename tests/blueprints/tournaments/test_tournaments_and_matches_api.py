"""End-to-end HTTP API and RBAC tests for /api/tournaments and /api/matches."""

from __future__ import annotations

import pytest

from tests.factories import (
    auth_headers,
    create_game,
    create_session,
    create_team,
    create_user,
)


@pytest.mark.http
def test_end_to_end_tournament_matches_and_stats_finish_api(client, clean_db):
    org = create_user(clean_db, roles=("player", "organizer"))
    other_org = create_user(clean_db, roles=("player", "organizer"))
    p1 = create_user(clean_db)
    p2 = create_user(clean_db)
    p3 = create_user(clean_db)
    outsider = create_user(clean_db)

    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    other_org_h = auth_headers(create_session(clean_db, other_org["user_id"]))
    p1_h = auth_headers(create_session(clean_db, p1["user_id"]))
    p2_h = auth_headers(create_session(clean_db, p2["user_id"]))
    p3_h = auth_headers(create_session(clean_db, p3["user_id"]))
    outsider_h = auth_headers(create_session(clean_db, outsider["user_id"]))

    game_id = create_game(clean_db, team_size=1)
    t1 = create_team(
        clean_db, game_id=game_id, captain_id=p1["user_id"], name="Alpha", tag="ALP"
    )
    t2 = create_team(
        clean_db, game_id=game_id, captain_id=p2["user_id"], name="Bravo", tag="BRV"
    )
    t3 = create_team(
        clean_db, game_id=game_id, captain_id=p3["user_id"], name="Charlie", tag="CHR"
    )

    # 1. Non-organizer cannot create tournament (403); guest gets 401
    assert client.post("/api/tournaments", json={}).status_code == 401
    assert client.post("/api/tournaments", headers=p1_h, json={}).status_code == 403

    # 2. Organizer creates draft tournament (201) and updates it (200)
    res = client.post(
        "/api/tournaments",
        headers=org_h,
        json={
            "game_id": game_id,
            "name": "BeeStrike Open",
            "start_date": "2026-09-01",
            "end_date": "2026-09-05",
            "max_teams": 4,
            "prize_pool": "1000.00",
        },
    )
    assert res.status_code == 201
    tr_id = res.get_json()["tournament_id"]

    res_upd = client.put(
        f"/api/tournaments/{tr_id}",
        headers=org_h,
        json={"description": "Official campus tournament"},
    )
    assert res_upd.status_code == 200
    assert res_upd.get_json()["description"] == "Official campus tournament"

    # 3. Open registration with note
    res_open = client.post(
        f"/api/tournaments/{tr_id}/open",
        headers=org_h,
        json={"note": "Registration opened"},
    )
    assert res_open.status_code == 200
    assert res_open.get_json()["status"] == "registration_open"

    # 4. Eligible check enforces Captain RBAC
    assert (
        client.get(
            f"/api/tournaments/eligible?team_id={t1}", headers=outsider_h
        ).status_code
        == 403
    )
    elig = client.get(f"/api/tournaments/eligible?team_id={t1}", headers=p1_h)
    assert elig.status_code == 200
    assert len(elig.get_json()["tournaments"]) == 1

    # 5. Captains register; p3 withdraws (BS-010 decided_by/at remain null)
    r1 = client.post(
        f"/api/tournaments/{tr_id}/registrations", headers=p1_h, json={"team_id": t1}
    )
    r2 = client.post(
        f"/api/tournaments/{tr_id}/registrations", headers=p2_h, json={"team_id": t2}
    )
    r3 = client.post(
        f"/api/tournaments/{tr_id}/registrations", headers=p3_h, json={"team_id": t3}
    )
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r3.status_code == 201
    r1_id = r1.get_json()["registration_id"]
    r2_id = r2.get_json()["registration_id"]
    r3_id = r3.get_json()["registration_id"]

    w3 = client.post(f"/api/tournaments/registrations/{r3_id}/withdraw", headers=p3_h)
    assert w3.status_code == 200
    assert w3.get_json()["decided_by"] is None
    assert w3.get_json()["decided_at"] is None

    # 6. Approve r1 & r2, seed r1, check FR-010 overview
    assert (
        client.post(
            f"/api/tournaments/registrations/{r1_id}/approve", headers=other_org_h
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/tournaments/registrations/{r1_id}/approve", headers=org_h
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/tournaments/registrations/{r2_id}/approve", headers=org_h
        ).status_code
        == 200
    )
    assert (
        client.patch(
            f"/api/tournaments/registrations/{r1_id}/seed",
            headers=org_h,
            json={"seed": 1},
        ).status_code
        == 200
    )

    ov = client.get(f"/api/tournaments/{tr_id}/registrations", headers=org_h)
    assert ov.status_code == 200
    ov_data = ov.get_json()
    assert ov_data["remaining_slots"] == 2
    assert ov_data["counts"]["approved"] == 2
    assert ov_data["counts"]["withdrawn"] == 1

    # 7. Close registration -> generate Bo3 bracket -> schedule -> start tournament
    assert (
        client.post(f"/api/tournaments/{tr_id}/close", headers=org_h).status_code == 200
    )
    gen = client.post(
        f"/api/matches/tournaments/{tr_id}/generate",
        headers=org_h,
        json={"best_of": 3},
    )
    assert gen.status_code == 201
    assert gen.get_json()["matches_created"] == 1

    bracket = client.get(f"/api/matches/tournaments/{tr_id}").get_json()
    match_id = bracket[0]["match_id"]
    assert bracket[0]["team1_seed"] == 1

    # Bad timestamp returns 400 (not 500)
    assert (
        client.patch(
            f"/api/matches/{match_id}/schedule",
            headers=org_h,
            json={"scheduled_at": "bad-date"},
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/matches/{match_id}/schedule",
            headers=org_h,
            json={"scheduled_at": "2026-09-02T18:00:00Z"},
        ).status_code
        == 200
    )

    assert (
        client.post(f"/api/tournaments/{tr_id}/start", headers=org_h).status_code == 200
    )

    # 8. Captain p1 submits Bo3 report -> organizer reviews & confirms
    rep = client.post(
        f"/api/matches/{match_id}/reports",
        headers=p1_h,
        json={
            "reporting_team_id": t1,
            "team1_score": 2,
            "team2_score": 1,
            "winner_team_id": t1,
        },
    )
    assert rep.status_code == 201
    report_id = rep.get_json()["report_id"]

    queue = client.get(
        f"/api/matches/needs-review?tournament_id={tr_id}", headers=org_h
    )
    assert queue.status_code == 200
    assert len(queue.get_json()) == 1

    conf = client.post(f"/api/matches/reports/{report_id}/confirm", headers=org_h)
    assert conf.status_code == 200
    assert conf.get_json()["winner_team_id"] == t1

    # 9. Finish tournament via Stats FR-001 -> placements frozen cleanly
    fin = client.post(
        f"/api/stats/tournaments/{tr_id}/finish",
        headers=org_h,
        json={"note": "GG!"},
    )
    assert fin.status_code == 200
    placements = fin.get_json()["placements"]
    assert placements[0]["team_id"] == t1
    assert placements[0]["place_from"] == 1


@pytest.mark.http
def test_tournaments_api_read_cancel_reject_and_rbac_matrix(client, clean_db):
    org = create_user(clean_db, roles=("player", "organizer"))
    other_org = create_user(clean_db, roles=("player", "organizer"))
    c1 = create_user(clean_db)
    c2 = create_user(clean_db)

    org_h = auth_headers(create_session(clean_db, org["user_id"]))
    other_org_h = auth_headers(create_session(clean_db, other_org["user_id"]))
    c1_h = auth_headers(create_session(clean_db, c1["user_id"]))
    c2_h = auth_headers(create_session(clean_db, c2["user_id"]))

    game_id = create_game(clean_db, team_size=1)
    t1 = create_team(clean_db, game_id=game_id, captain_id=c1["user_id"])
    t2 = create_team(clean_db, game_id=game_id, captain_id=c2["user_id"])

    # Validation error on prize_pool overflow -> 400
    bad_create = client.post(
        "/api/tournaments",
        headers=org_h,
        json={
            "game_id": game_id,
            "name": "Huge Pool",
            "start_date": "2026-11-01",
            "end_date": "2026-11-02",
            "max_teams": 4,
            "prize_pool": "99999999999.00",
        },
    )
    assert bad_create.status_code == 400

    tr_resp = client.post(
        "/api/tournaments",
        headers=org_h,
        json={
            "game_id": game_id,
            "name": "API Matrix Cup",
            "start_date": "2026-11-01",
            "end_date": "2026-11-02",
            "max_teams": 4,
            "prize_pool": "250.00",
        },
    )
    assert tr_resp.status_code == 201
    tr_id = tr_resp.get_json()["tournament_id"]

    # GET /api/tournaments (public, filters, invalid status -> 400)
    list_ok = client.get(f"/api/tournaments?game_id={game_id}&status=draft")
    assert list_ok.status_code == 200
    assert list_ok.get_json()["count"] == 1
    assert client.get("/api/tournaments?status=bogus").status_code == 400

    # GET /api/tournaments/<id> (public 200 + 404)
    det_ok = client.get(f"/api/tournaments/{tr_id}")
    assert det_ok.status_code == 200
    assert det_ok.get_json()["name"] == "API Matrix Cup"
    assert client.get("/api/tournaments/999999").status_code == 404

    # RBAC matrix on update/open/close/start/cancel/registrations
    assert client.put(f"/api/tournaments/{tr_id}", json={"name": "X"}).status_code == 401
    assert (
        client.put(
            f"/api/tournaments/{tr_id}", headers=other_org_h, json={"name": "X"}
        ).status_code
        == 403
    )
    assert client.post(f"/api/tournaments/{tr_id}/open", json={}).status_code == 401
    assert (
        client.post(
            f"/api/tournaments/{tr_id}/open", headers=other_org_h, json={}
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/tournaments/{tr_id}/registrations", headers=other_org_h
        ).status_code
        == 403
    )

    # Missing team_id on eligible & register -> 400
    assert client.get("/api/tournaments/eligible", headers=c1_h).status_code == 400
    assert (
        client.post(
            f"/api/tournaments/{tr_id}/registrations", headers=c1_h, json={}
        ).status_code
        == 400
    )

    # Open registration, register t1 & t2, duplicate register -> 409
    assert (
        client.post(f"/api/tournaments/{tr_id}/open", headers=org_h, json={}).status_code
        == 200
    )
    r1 = client.post(
        f"/api/tournaments/{tr_id}/registrations", headers=c1_h, json={"team_id": t1}
    )
    assert r1.status_code == 201
    r1_id = r1.get_json()["registration_id"]
    assert (
        client.post(
            f"/api/tournaments/{tr_id}/registrations", headers=c1_h, json={"team_id": t1}
        ).status_code
        == 409
    )

    r2 = client.post(
        f"/api/tournaments/{tr_id}/registrations", headers=c2_h, json={"team_id": t2}
    )
    assert r2.status_code == 201
    r2_id = r2.get_json()["registration_id"]

    # Reject registration (401/403/200)
    assert (
        client.post(f"/api/tournaments/registrations/{r2_id}/reject").status_code == 401
    )
    assert (
        client.post(
            f"/api/tournaments/registrations/{r2_id}/reject", headers=other_org_h
        ).status_code
        == 403
    )
    rej = client.post(
        f"/api/tournaments/registrations/{r2_id}/reject", headers=org_h
    )
    assert rej.status_code == 200
    assert rej.get_json()["status"] == "rejected"

    # Seed missing field -> 400; non-assigned organizer -> 403
    assert (
        client.patch(
            f"/api/tournaments/registrations/{r1_id}/seed", headers=org_h, json={}
        ).status_code
        == 400
    )
    assert (
        client.patch(
            f"/api/tournaments/registrations/{r1_id}/seed",
            headers=other_org_h,
            json={"seed": 1},
        ).status_code
        == 403
    )

    # Cancel tournament (401/403/200, then second cancel -> 409/422)
    assert client.post(f"/api/tournaments/{tr_id}/cancel", json={}).status_code == 401
    assert (
        client.post(
            f"/api/tournaments/{tr_id}/cancel", headers=other_org_h, json={}
        ).status_code
        == 403
    )
    canc = client.post(
        f"/api/tournaments/{tr_id}/cancel",
        headers=org_h,
        json={"note": "Cancelled via API"},
    )
    assert canc.status_code == 200
    assert canc.get_json()["status"] == "cancelled"

    # Frozen pending registration cannot be withdrawn after cancellation
    w_after_cancel = client.post(
        f"/api/tournaments/registrations/{r1_id}/withdraw", headers=c1_h
    )
    assert w_after_cancel.status_code in (409, 422)

    # Cancelling an already cancelled tournament fails
    assert (
        client.post(
            f"/api/tournaments/{tr_id}/cancel", headers=org_h, json={}
        ).status_code
        in (409, 422)
    )
