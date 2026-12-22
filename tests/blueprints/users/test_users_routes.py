"""Flask HTTP and RBAC integration tests for the users JSON API (/api/*, FR-001..FR-017)."""

from __future__ import annotations

import pytest

from tests.factories import (
    auth_headers,
    create_game,
    create_session,
    create_tournament,
    create_user,
)


@pytest.mark.http
def test_patch_me_password_closes_all_sessions_and_clears_cookie(clean_db, flask_app):
    """FR-009 & BS-013 end-to-end HTTP test for PATCH /api/me/password."""
    desktop_client = flask_app.test_client()
    mobile_client = flask_app.test_client()

    # Unauthenticated -> 401
    assert desktop_client.patch("/api/me/password", json={}).status_code == 401

    reg = desktop_client.post(
        "/api/auth/register",
        json={
            "username": "http_pw_user",
            "email": "httppw@beestrike.local",
            "password": "OldPassword123!",
        },
    )
    assert reg.status_code == 201
    user_id = reg.get_json()["user"]["user_id"]

    # Open two independent device sessions (desktop + mobile)
    login_desktop = desktop_client.post(
        "/api/auth/login",
        json={"username": "http_pw_user", "password": "OldPassword123!"},
    )
    assert login_desktop.status_code == 200
    desktop_token = login_desktop.get_json()["token"]

    login_mobile = mobile_client.post(
        "/api/auth/login",
        json={"username": "http_pw_user", "password": "OldPassword123!"},
    )
    assert login_mobile.status_code == 200
    mobile_token = login_mobile.get_json()["token"]

    # Wrong current password -> 401 and sessions stay alive
    bad_resp = desktop_client.patch(
        "/api/me/password",
        headers=auth_headers(desktop_token),
        json={
            "current_password": "WrongPassword!",
            "new_password": "NewPassword456!",
        },
    )
    assert bad_resp.status_code == 401
    assert (
        desktop_client.get(
            "/api/auth/me", headers=auth_headers(desktop_token)
        ).status_code
        == 200
    )

    # Valid password change -> 200, closes both sessions, clears cookie
    ok_resp = desktop_client.patch(
        "/api/me/password",
        headers=auth_headers(desktop_token),
        json={
            "current_password": "OldPassword123!",
            "new_password": "NewPassword456!",
        },
    )
    assert ok_resp.status_code == 200
    body = ok_resp.get_json()
    assert body == {"ok": True, "sessions_closed": 2}

    set_cookies = ok_resp.headers.getlist("Set-Cookie")
    assert any(
        "beestrike_session=" in hdr and ("Expires=" in hdr or "Max-Age=0" in hdr)
        for hdr in set_cookies
    )

    # Both previously active tokens are now rejected with 401
    assert (
        desktop_client.get(
            "/api/auth/me", headers=auth_headers(desktop_token)
        ).status_code
        == 401
    )
    assert (
        mobile_client.get(
            "/api/auth/me", headers=auth_headers(mobile_token)
        ).status_code
        == 401
    )

    # DB rows carry end_reason = 'password_changed'
    with clean_db.cursor() as cur:
        cur.execute(
            "SELECT ended_at, end_reason FROM user_sessions WHERE user_id = %s",
            (user_id,),
        )
        sessions = cur.fetchall()
    assert len(sessions) == 2
    assert all(
        s["ended_at"] is not None and s["end_reason"] == "password_changed"
        for s in sessions
    )

    # User must sign in again with the new password
    assert (
        desktop_client.post(
            "/api/auth/login",
            json={"username": "http_pw_user", "password": "OldPassword123!"},
        ).status_code
        == 401
    )
    re_login = desktop_client.post(
        "/api/auth/login",
        json={"username": "http_pw_user", "password": "NewPassword456!"},
    )
    assert re_login.status_code == 200
    new_token = re_login.get_json()["token"]
    assert (
        desktop_client.get("/api/auth/me", headers=auth_headers(new_token)).status_code
        == 200
    )


@pytest.mark.http
def test_guest_only_register_login_and_login_required_logout(clean_db, client):
    """FR-006, FR-007 (guest-only) and FR-008 (login_required logout)."""
    # Guest cannot log out -> 401
    assert client.post("/api/auth/logout").status_code == 401

    # Guest can register and log in
    reg = client.post(
        "/api/auth/register",
        json={
            "username": "guest_rule_user",
            "email": "guestrule@beestrike.local",
            "password": "Password123!",
        },
    )
    assert reg.status_code == 201

    login_resp = client.post(
        "/api/auth/login",
        json={"username": "guest_rule_user", "password": "Password123!"},
    )
    assert login_resp.status_code == 200

    # Authenticated user cannot register or log in again -> 403
    assert (
        client.post(
            "/api/auth/register",
            json={
                "username": "another_user",
                "email": "another@beestrike.local",
                "password": "Password123!",
            },
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/auth/login",
            json={"username": "guest_rule_user", "password": "Password123!"},
        ).status_code
        == 403
    )

    # Authenticated user logs out -> 200 and cookie is cleared
    logout_resp = client.post("/api/auth/logout")
    assert logout_resp.status_code == 200
    assert logout_resp.get_json() == {"ok": True, "session_closed": True}
    assert client.get("/api/auth/me").status_code == 401


@pytest.mark.http
def test_delete_own_session_clears_cookie_for_current_and_rejects_expired(
    clean_db, flask_app
):
    """FR-005: closing own current session clears cookie; expired session returns 404."""
    c1 = flask_app.test_client()
    c2 = flask_app.test_client()

    c1.post(
        "/api/auth/register",
        json={
            "username": "sess_http_user",
            "email": "sesshttp@beestrike.local",
            "password": "Password123!",
        },
    )
    s1 = c1.post(
        "/api/auth/login",
        json={"username": "sess_http_user", "password": "Password123!"},
    ).get_json()
    s2 = c2.post(
        "/api/auth/login",
        json={"username": "sess_http_user", "password": "Password123!"},
    ).get_json()

    # Backdate s2 past 30-min timeout
    with clean_db.cursor() as cur:
        cur.execute(
            """
            UPDATE user_sessions
            SET created_at = now() - INTERVAL '45 minutes',
                last_seen_at = now() - INTERVAL '40 minutes'
            WHERE session_id = %s
            """,
            (s2["session"]["session_id"],),
        )

    # Deleting expired session -> 404
    assert (
        c1.delete(f"/api/me/sessions/{s2['session']['session_id']}").status_code == 404
    )

    # Deleting own current session -> 200 and clears cookie
    del_resp = c1.delete(f"/api/me/sessions/{s1['session']['session_id']}")
    assert del_resp.status_code == 200
    assert any(
        "beestrike_session=" in hdr and ("Expires=" in hdr or "Max-Age=0" in hdr)
        for hdr in del_resp.headers.getlist("Set-Cookie")
    )
    assert c1.get("/api/auth/me").status_code == 401


@pytest.mark.http
def test_profile_and_admin_routes_enforce_rbac_and_rules(clean_db, client):
    admin = create_user(clean_db, roles=("player", "admin"))
    org1 = create_user(clean_db, roles=("player", "organizer"))
    org2 = create_user(clean_db, roles=("player", "organizer"))
    player = create_user(clean_db, roles=("player",))

    admin_token = create_session(clean_db, admin["user_id"])
    player_token = create_session(clean_db, player["user_id"])

    # Own profile PUT/GET + public profile GET
    put_profile = client.put(
        "/api/profile",
        headers=auth_headers(player_token),
        json={"gamertag": "ApiStar", "country_code": "tr", "bio": "Rifler"},
    )
    assert put_profile.status_code == 200
    assert put_profile.get_json()["profile"]["gamertag"] == "ApiStar"

    pub_profile = client.get(f"/api/players/{player['user_id']}/profile")
    assert pub_profile.status_code == 200
    assert pub_profile.get_json()["profile"]["country_code"] == "TR"

    assert client.get("/api/admin/users").status_code == 401
    assert (
        client.get("/api/admin/users", headers=auth_headers(player_token)).status_code
        == 403
    )

    users_resp = client.get("/api/admin/users", headers=auth_headers(admin_token))
    assert users_resp.status_code == 200
    assert len(users_resp.get_json()["users"]) == 4

    # Boolean organizer_id must be rejected as 400 (not coerced to int 1)
    bool_resp = client.patch(
        "/api/admin/tournaments/1/organizer",
        headers=auth_headers(admin_token),
        json={"organizer_id": True},
    )
    assert bool_resp.status_code == 400

    # FR-017: finished tournament cannot be reassigned -> 409
    game_id = create_game(clean_db, name="Apex", team_size=3)
    finished_tr = create_tournament(
        clean_db, game_id=game_id, organizer_id=org1["user_id"], status="finished"
    )
    frozen_resp = client.patch(
        f"/api/admin/tournaments/{finished_tr}/organizer",
        headers=auth_headers(admin_token),
        json={"organizer_id": org2["user_id"]},
    )
    assert frozen_resp.status_code == 409
