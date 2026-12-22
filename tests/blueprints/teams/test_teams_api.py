"""HTTP JSON API tests for ``/api/teams/*`` (13 endpoints, RBAC, and error mapping)."""

from __future__ import annotations

from tests.factories import auth_headers, create_session, create_user


def _create_admin(db_conn):
    admin = create_user(db_conn)
    with db_conn.cursor() as cur:
        cur.execute("SELECT * FROM roles LIMIT 1")
        sample = cur.fetchone()
        role_col = "role_name" if sample and "role_name" in sample else "code"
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


def _extract_id(payload: dict, *keys: str) -> int:
    for key in keys:
        if key in payload:
            return int(payload[key])
    for container in ("game", "team", "join_request", "request", "data"):
        sub = payload.get(container)
        if isinstance(sub, dict):
            for key in keys:
                if key in sub:
                    return int(sub[key])
    raise AssertionError(f"Missing id in response: {payload}")


def test_games_api_rbac_crud_and_error_codes(client, clean_db):
    # Public GET /api/teams/games
    resp = client.get("/api/teams/games")
    assert resp.status_code == 200
    body = resp.get_json()
    assert isinstance(body, (list, dict))
    if isinstance(body, dict):
        assert "games" in body

    # Guest write -> 401
    assert (
        client.post("/api/teams/games", json={"name": "Valorant", "team_size": 5}).status_code
        == 401
    )

    # Regular user write -> 403
    member = create_user(clean_db)
    clean_db.commit()
    member_headers = _auth_for(clean_db, member)
    assert (
        client.post(
            "/api/teams/games",
            json={"name": "Valorant", "team_size": 5},
            headers=member_headers,
        ).status_code
        == 403
    )

    # Admin CRUD
    admin = _create_admin(clean_db)
    admin_headers = _auth_for(clean_db, admin)

    # Invalid payload -> 400
    bad = client.post(
        "/api/teams/games",
        json={"name": "Val", "team_size": True},
        headers=admin_headers,
    )
    assert bad.status_code == 400

    created = client.post(
        "/api/teams/games",
        json={"name": "Valorant", "genre": "FPS", "team_size": 5},
        headers=admin_headers,
    )
    assert created.status_code == 201
    created_json = created.get_json()
    game_id = _extract_id(created_json, "game_id", "id")

    # Duplicate name -> 409
    dup = client.post(
        "/api/teams/games",
        json={"name": "valorant", "genre": "FPS", "team_size": 5},
        headers=admin_headers,
    )
    assert dup.status_code == 409

    # Update
    upd = client.put(
        f"/api/teams/games/{game_id}",
        json={"name": "Valorant Ranked", "genre": "FPS", "team_size": 6},
        headers=admin_headers,
    )
    assert upd.status_code == 200
    upd_json = upd.get_json()
    game_obj = upd_json.get("game", upd_json)
    assert game_obj["team_size"] == 6

    # Missing game -> 404
    assert client.delete("/api/teams/games/999999", headers=admin_headers).status_code == 404

    # Delete
    deleted = client.delete(f"/api/teams/games/{game_id}", headers=admin_headers)
    assert deleted.status_code in (200, 204)


def test_teams_and_join_requests_api_lifecycle_and_errors(client, clean_db):
    admin = _create_admin(clean_db)
    admin_headers = _auth_for(clean_db, admin)
    game_resp = client.post(
        "/api/teams/games",
        json={"name": "Rocket League", "genre": "Sports", "team_size": 2},
        headers=admin_headers,
    )
    assert game_resp.status_code == 201
    game_id = _extract_id(game_resp.get_json(), "game_id", "id")

    cap = create_user(clean_db)
    p2 = create_user(clean_db)
    outsider = create_user(clean_db)
    clean_db.commit()

    cap_headers = _auth_for(clean_db, cap)
    p2_headers = _auth_for(clean_db, p2)
    outsider_headers = _auth_for(clean_db, outsider)

    # Public list & 404 detail
    assert client.get("/api/teams").status_code == 200
    assert client.get("/api/teams/999999").status_code == 404

    # Guest create -> 401
    assert (
        client.post(
            "/api/teams", json={"game_id": game_id, "name": "Hornets", "tag": "HRN"}
        ).status_code
        == 401
    )

    # Create team as cap
    team_resp = client.post(
        "/api/teams",
        json={"game_id": game_id, "name": "Hornets", "tag": "HRN"},
        headers=cap_headers,
    )
    assert team_resp.status_code == 201
    team_id = _extract_id(team_resp.get_json(), "team_id", "id")
    assert client.get(f"/api/teams/{team_id}").status_code == 200

    # Send join request as p2
    req_resp = client.post(
        f"/api/teams/{team_id}/join-requests",
        json={"message": "ready"},
        headers=p2_headers,
    )
    assert req_resp.status_code == 201
    request_id = _extract_id(req_resp.get_json(), "request_id", "id")

    # Duplicate pending -> 409
    assert (
        client.post(
            f"/api/teams/{team_id}/join-requests",
            json={"message": "again"},
            headers=p2_headers,
        ).status_code
        == 409
    )

    # Non-captain cannot list queue -> 403
    assert client.get(f"/api/teams/{team_id}/join-requests", headers=p2_headers).status_code == 403

    # Captain lists & accepts request
    queue_resp = client.get(f"/api/teams/{team_id}/join-requests", headers=cap_headers)
    assert queue_resp.status_code == 200

    # Invalid decision -> 400
    bad_decide = client.post(
        f"/api/teams/join-requests/{request_id}/decide",
        json={"decision": "maybe"},
        headers=cap_headers,
    )
    assert bad_decide.status_code == 400

    accept_resp = client.post(
        f"/api/teams/join-requests/{request_id}/decide",
        json={"decision": "accepted"},
        headers=cap_headers,
    )
    assert accept_resp.status_code == 200

    # Outsider cannot transfer captain -> 403
    assert (
        client.patch(
            f"/api/teams/{team_id}/captain",
            json={"captain_id": p2["user_id"]},
            headers=outsider_headers,
        ).status_code
        == 403
    )

    # Transfer captain, remove member, disband
    assert (
        client.patch(
            f"/api/teams/{team_id}/captain",
            json={"captain_id": p2["user_id"]},
            headers=cap_headers,
        ).status_code
        == 200
    )

    assert (
        client.post(
            f"/api/teams/{team_id}/members/{cap['user_id']}/remove",
            headers=p2_headers,
        ).status_code
        == 200
    )
    assert client.post(f"/api/teams/{team_id}/disband", headers=p2_headers).status_code == 200