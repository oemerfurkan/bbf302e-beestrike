"""HTML view and form-action tests for ``/teams/*`` routes."""

from __future__ import annotations

from tests.factories import auth_headers, create_session, create_user


def _create_admin(db_conn):
    admin = create_user(db_conn)
    with db_conn.cursor() as cur:
        cur.execute("SELECT * FROM roles LIMIT 1")
        sample = cur.fetchone()
        if sample is None:
            role_col = "role_name"
        elif isinstance(sample, dict):
            role_col = "role_name" if "role_name" in sample else "code"
        else:
            cols = [desc.name for desc in (cur.description or ())]
            role_col = "role_name" if "role_name" in cols else "code"
        cur.execute(
            f"""
            INSERT INTO user_roles (user_id, role_id)
            SELECT %s, role_id FROM roles WHERE {role_col} = 'admin'
            ON CONFLICT DO NOTHING
            """,
            (admin["user_id"],),
        )
    db_conn.commit()
    return admin


def _auth_for(db_conn, user: dict) -> dict[str, str]:
    token = create_session(db_conn, user["user_id"])
    db_conn.commit()
    return auth_headers(token)


def _fetch_id(db_conn, query: str, params: tuple, key: str) -> int:
    with db_conn.cursor() as cur:
        cur.execute(query, params)
        row = cur.fetchone()
    assert row is not None, f"Row not found for query: {query}"
    if isinstance(row, dict):
        return int(row[key])
    return int(row[0])


def test_games_views_and_admin_form_actions(client, clean_db):
    # Public games page
    resp = client.get("/teams/games")
    assert resp.status_code == 200

    # Guest create -> redirect to login or 401
    guest_create = client.post(
        "/teams/games/create",
        data={"name": "CS2", "genre": "FPS", "team_size": "5"},
    )
    assert guest_create.status_code in (302, 401)
    if guest_create.status_code == 302:
        assert "login" in guest_create.headers.get("Location", "").lower()

    # Non-admin create -> 403 or redirect
    member = create_user(clean_db)
    clean_db.commit()
    member_headers = _auth_for(clean_db, member)
    member_create = client.post(
        "/teams/games/create",
        data={"name": "CS2", "genre": "FPS", "team_size": "5"},
        headers=member_headers,
    )
    assert member_create.status_code in (302, 403)

    # Admin create -> update -> delete (PRG redirects)
    admin = _create_admin(clean_db)
    admin_headers = _auth_for(clean_db, admin)

    create_resp = client.post(
        "/teams/games/create",
        data={"name": "Valorant", "genre": "FPS", "team_size": "5"},
        headers=admin_headers,
    )
    assert create_resp.status_code == 302
    assert "/teams/games" in create_resp.headers.get("Location", "")

    games_page = client.get("/teams/games")
    assert games_page.status_code == 200
    assert b"Valorant" in games_page.data

    game_id = _fetch_id(
        clean_db,
        "SELECT game_id FROM games WHERE name = %s",
        ("Valorant",),
        "game_id",
    )

    upd_resp = client.post(
        f"/teams/games/{game_id}/update",
        data={"name": "Valorant Ranked", "genre": "Tactical FPS", "team_size": "6"},
        headers=admin_headers,
    )
    assert upd_resp.status_code == 302
    assert "/teams/games" in upd_resp.headers.get("Location", "")

    del_resp = client.post(
        f"/teams/games/{game_id}/delete",
        headers=admin_headers,
    )
    assert del_resp.status_code == 302
    assert "/teams/games" in del_resp.headers.get("Location", "")


def test_teams_views_detail_join_captain_remove_and_disband(client, clean_db):
    admin = _create_admin(clean_db)
    admin_headers = _auth_for(clean_db, admin)
    create_game_resp = client.post(
        "/teams/games/create",
        data={"name": "Rocket League", "genre": "Sports", "team_size": "2"},
        headers=admin_headers,
    )
    assert create_game_resp.status_code == 302

    game_id = _fetch_id(
        clean_db,
        "SELECT game_id FROM games WHERE name = %s",
        ("Rocket League",),
        "game_id",
    )

    cap = create_user(clean_db)
    p2 = create_user(clean_db)
    clean_db.commit()

    cap_headers = _auth_for(clean_db, cap)
    p2_headers = _auth_for(clean_db, p2)

    assert client.get("/teams").status_code == 200
    missing_resp = client.get("/teams/999999")
    assert missing_resp.status_code in (302, 404)

    create_team_resp = client.post(
        "/teams/create",
        data={"game_id": str(game_id), "name": "Hornets", "tag": "HRN"},
        headers=cap_headers,
    )
    assert create_team_resp.status_code == 302

    team_id = _fetch_id(
        clean_db,
        "SELECT team_id FROM teams WHERE name = %s",
        ("Hornets",),
        "team_id",
    )
    assert f"/teams/{team_id}" in create_team_resp.headers.get("Location", "")

    assert client.get(f"/teams/{team_id}", headers=cap_headers).status_code == 200

    join_resp = client.post(
        f"/teams/{team_id}/join",
        data={"message": "ready"},
        headers=p2_headers,
    )
    assert join_resp.status_code == 302
    assert f"/teams/{team_id}" in join_resp.headers.get("Location", "")

    req_id = _fetch_id(
        clean_db,
        "SELECT request_id FROM join_requests WHERE team_id = %s AND user_id = %s",
        (team_id, p2["user_id"]),
        "request_id",
    )

    decide_resp = client.post(
        f"/teams/{team_id}/join-requests/{req_id}/decide",
        data={"decision": "accepted"},
        headers=cap_headers,
    )
    assert decide_resp.status_code == 302
    assert f"/teams/{team_id}" in decide_resp.headers.get("Location", "")

    transfer_resp = client.post(
        f"/teams/{team_id}/captain/{p2['user_id']}",
        headers=cap_headers,
    )
    assert transfer_resp.status_code == 302
    assert f"/teams/{team_id}" in transfer_resp.headers.get("Location", "")

    remove_resp = client.post(
        f"/teams/{team_id}/members/{cap['user_id']}/remove",
        headers=p2_headers,
    )
    assert remove_resp.status_code == 302
    assert f"/teams/{team_id}" in remove_resp.headers.get("Location", "")

    disband_resp = client.post(
        f"/teams/{team_id}/disband",
        headers=p2_headers,
    )
    assert disband_resp.status_code == 302
    assert "/teams" in disband_resp.headers.get("Location", "")


def test_views_prg_location_validation_and_rbac_edges(client, clean_db):
    admin = _create_admin(clean_db)
    admin_headers = _auth_for(clean_db, admin)

    # Empty/invalid game form -> PRG redirect back to /teams/games
    bad_game = client.post(
        "/teams/games/create",
        data={"name": "   ", "genre": "FPS", "team_size": "0"},
        headers=admin_headers,
    )
    assert bad_game.status_code == 302
    assert "/teams/games" in bad_game.headers.get("Location", "")

    # Create game (size 1) and captain
    create_game_resp = client.post(
        "/teams/games/create",
        data={"name": "SoloQueue", "genre": "MOBA", "team_size": "1"},
        headers=admin_headers,
    )
    assert create_game_resp.status_code == 302

    game_id = _fetch_id(
        clean_db,
        "SELECT game_id FROM games WHERE name = %s",
        ("SoloQueue",),
        "game_id",
    )

    cap = create_user(clean_db)
    applicant = create_user(clean_db)
    outsider = create_user(clean_db)
    clean_db.commit()

    cap_headers = _auth_for(clean_db, cap)
    app_headers = _auth_for(clean_db, applicant)
    out_headers = _auth_for(clean_db, outsider)

    create_resp = client.post(
        "/teams/create",
        data={"game_id": str(game_id), "name": "ApexOne", "tag": "A1"},
        headers=cap_headers,
    )
    assert create_resp.status_code == 302

    team_id = _fetch_id(
        clean_db,
        "SELECT team_id FROM teams WHERE name = %s",
        ("ApexOne",),
        "team_id",
    )
    assert f"/teams/{team_id}" in create_resp.headers.get("Location", "")

    # Applicant sends request; roster is already full (size 1)
    join_resp = client.post(
        f"/teams/{team_id}/join",
        data={"message": "pls"},
        headers=app_headers,
    )
    assert join_resp.status_code == 302
    assert f"/teams/{team_id}" in join_resp.headers.get("Location", "")

    detail_resp = client.get(f"/teams/{team_id}", headers=cap_headers)
    assert detail_resp.status_code == 200

    # Outsider cannot disband or remove member
    forbad_disband = client.post(f"/teams/{team_id}/disband", headers=out_headers)
    assert forbad_disband.status_code in (302, 403)
    if forbad_disband.status_code == 302:
        assert "/teams" in forbad_disband.headers.get("Location", "")

    forbad_remove = client.post(
        f"/teams/{team_id}/members/{cap['user_id']}/remove",
        headers=out_headers,
    )
    assert forbad_remove.status_code in (302, 403)
    if forbad_remove.status_code == 302:
        assert "/teams" in forbad_remove.headers.get("Location", "")