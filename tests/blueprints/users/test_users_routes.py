"""Flask HTTP and RBAC integration tests for the users blueprint (FR-001..FR-017)."""
from __future__ import annotations

import pytest

from tests.factories import auth_headers, create_session, create_user


@pytest.mark.http
def test_patch_me_password_closes_all_sessions_and_clears_cookie(clean_db, client):
    """FR-009 & BS-013 end-to-end HTTP test for PATCH /me/password."""
    # Unauthenticated -> 401
    assert client.patch("/me/password", json={}).status_code == 401

    reg = client.post(
        "/auth/register",
        json={
            "username": "http_pw_user",
            "email": "httppw@beestrike.local",
            "password": "OldPassword123!",
        },
    )
    assert reg.status_code == 201
    user_id = reg.get_json()["user"]["user_id"]

    # Open two sessions (e.g. desktop browser cookie + mobile Bearer token)
    login_desktop = client.post(
        "/auth/login",
        json={"username": "http_pw_user", "password": "OldPassword123!"},
    )
    assert login_desktop.status_code == 200
    desktop_token = login_desktop.get_json()["token"]

    login_mobile = client.post(
        "/auth/login",
        json={"username": "http_pw_user", "password": "OldPassword123!"},
    )
    assert login_mobile.status_code == 200
    mobile_token = login_mobile.get_json()["token"]

    # Wrong current password -> 401 and sessions stay alive
    bad_resp = client.patch(
        "/me/password",
        headers=auth_headers(desktop_token),
        json={
            "current_password": "WrongPassword!",
            "new_password": "NewPassword456!",
        },
    )
    assert bad_resp.status_code == 401
    assert client.get("/auth/me", headers=auth_headers(desktop_token)).status_code == 200

    # Valid password change -> 200, closes both sessions, clears cookie
    ok_resp = client.patch(
        "/me/password",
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
    assert client.get("/auth/me", headers=auth_headers(desktop_token)).status_code == 401
    assert client.get("/auth/me", headers=auth_headers(mobile_token)).status_code == 401

    # DB rows carry end_reason = 'password_changed'
    with clean_db.cursor() as cur:
        cur.execute(
            "SELECT ended_at, end_reason FROM user_sessions WHERE user_id = %s",
            (user_id,),
        )
        sessions = cur.fetchall()
    assert len(sessions) == 2
    assert all(s["ended_at"] is not None and s["end_reason"] == "password_changed" for s in sessions)

    # User must sign in again with the new password
    assert (
        client.post(
            "/auth/login",
            json={"username": "http_pw_user", "password": "OldPassword123!"},
        ).status_code
        == 401
    )
    re_login = client.post(
        "/auth/login",
        json={"username": "http_pw_user", "password": "NewPassword456!"},
    )
    assert re_login.status_code == 200
    new_token = re_login.get_json()["token"]
    assert client.get("/auth/me", headers=auth_headers(new_token)).status_code == 200


@pytest.mark.http
def test_admin_routes_enforce_rbac_and_bool_organizer_id(clean_db, client):
    admin = create_user(clean_db, roles=("player", "admin"))
    player = create_user(clean_db, roles=("player",))

    admin_token = create_session(clean_db, admin["user_id"])
    player_token = create_session(clean_db, player["user_id"])

    assert client.get("/admin/users").status_code == 401
    assert client.get("/admin/users", headers=auth_headers(player_token)).status_code == 403

    users_resp = client.get("/admin/users", headers=auth_headers(admin_token))
    assert users_resp.status_code == 200
    assert len(users_resp.get_json()["users"]) == 2

    # Boolean organizer_id must be rejected as 400 (not coerced to int 1)
    bool_resp = client.patch(
        "/admin/tournaments/1/organizer",
        headers=auth_headers(admin_token),
        json={"organizer_id": True},
    )
    assert bool_resp.status_code == 400
