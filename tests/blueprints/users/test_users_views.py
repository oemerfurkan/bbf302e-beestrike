"""Flask HTML/Jinja2 integration tests for the users frontend views (Issue #3)."""

from __future__ import annotations

import pytest

from tests.factories import (
    auth_headers,
    create_game,
    create_session,
    create_team,
    create_tournament,
    create_user,
)


@pytest.mark.http
def test_register_login_profile_public_profile_and_logout_html_flow(clean_db, client):
    """End-to-end HTML flow: /register -> /login -> /profile -> /players/<id> -> /logout."""
    assert client.get("/register").status_code == 200
    assert client.get("/login").status_code == 200

    reg_resp = client.post(
        "/register",
        data={
            "username": "ui_player",
            "email": "ui_player@beestrike.local",
            "password": "Password123!",
            "confirm_password": "Password123!",
        },
        follow_redirects=True,
    )
    assert reg_resp.status_code == 200
    assert b"Sign In to BeeStrike" in reg_resp.data

    login_resp = client.post(
        "/login",
        data={"username": "ui_player", "password": "Password123!"},
        follow_redirects=False,
    )
    assert login_resp.status_code == 302
    assert login_resp.headers["Location"].endswith("/profile")

    # Already signed in -> /login and /register redirect to /profile
    assert client.get("/login", follow_redirects=False).status_code == 302
    assert client.get("/register", follow_redirects=False).status_code == 302

    # Save player profile via HTML form
    save_resp = client.post(
        "/profile",
        data={
            "gamertag": "BeeStriker99",
            "country_code": "tr",
            "birth_date": "2003-04-12",
            "bio": "Entry fragger from ITU.",
        },
        follow_redirects=True,
    )
    assert save_resp.status_code == 200
    assert b"BeeStriker99" in save_resp.data

    with clean_db.cursor() as cur:
        cur.execute("SELECT user_id FROM users WHERE username = 'ui_player'")
        user_id = cur.fetchone()["user_id"]

    # Public profile page renders gamertag and bio
    pub_resp = client.get(f"/players/{user_id}")
    assert pub_resp.status_code == 200
    assert b"BeeStriker99" in pub_resp.data
    assert b"Entry fragger from ITU." in pub_resp.data

    # Missing player profile returns 404 error page
    assert client.get("/players/999999").status_code == 404

    # Logout clears cookie and redirects to home
    logout_resp = client.post("/logout", follow_redirects=False)
    assert logout_resp.status_code == 302
    assert client.get("/profile", follow_redirects=False).status_code == 302


@pytest.mark.http
def test_html_password_change_sessions_and_activity_pages(clean_db, flask_app):
    """FR-009 (BS-013), FR-005, and FR-011 HTML flows."""
    c1 = flask_app.test_client()
    c2 = flask_app.test_client()

    c1.post(
        "/register",
        data={
            "username": "ui_sec_user",
            "email": "ui_sec@beestrike.local",
            "password": "OldPassword123!",
            "confirm_password": "OldPassword123!",
        },
    )
    c1.post("/login", data={"username": "ui_sec_user", "password": "OldPassword123!"})
    c2.post("/login", data={"username": "ui_sec_user", "password": "OldPassword123!"})

    with clean_db.cursor() as cur:
        cur.execute("SELECT user_id FROM users WHERE username = 'ui_sec_user'")
        user_id = cur.fetchone()["user_id"]
        cur.execute(
            "SELECT session_id FROM user_sessions WHERE user_id = %s ORDER BY session_id ASC",
            (user_id,),
        )
        session_ids = [r["session_id"] for r in cur.fetchall()]
    assert len(session_ids) == 2

    # Sessions page lists both active sessions (without exposing raw DB IDs in visible text)
    sessions_resp = c1.get("/me/sessions")
    assert sessions_resp.status_code == 200
    assert f"/me/sessions/{session_ids[0]}/close".encode() in sessions_resp.data
    assert f"/me/sessions/{session_ids[1]}/close".encode() in sessions_resp.data

    # Close the second device session from c1
    close_resp = c1.post(f"/me/sessions/{session_ids[1]}/close", follow_redirects=True)
    assert close_resp.status_code == 200
    assert b"Session closed." in close_resp.data

    # Activity page (Q-03) renders team membership entry
    game_id = create_game(clean_db, name="Valorant", team_size=5)
    create_team(
        clean_db,
        game_id=game_id,
        captain_id=user_id,
        name="ITU Hornets",
        tag="HORN",
    )
    act_resp = c1.get("/me/activity")
    assert act_resp.status_code == 200
    assert b"ITU Hornets" in act_resp.data

    # Password change closes remaining active session and redirects to /login
    pw_resp = c1.post(
        "/me/password",
        data={
            "current_password": "OldPassword123!",
            "new_password": "NewPassword456!",
            "confirm_password": "NewPassword456!",
        },
        follow_redirects=False,
    )
    assert pw_resp.status_code == 302
    assert pw_resp.headers["Location"].endswith("/login")
    assert c1.get("/profile", follow_redirects=False).status_code == 302


@pytest.mark.http
def test_admin_users_html_rbac_and_actions(clean_db, client):
    """Admin HTML panel enforces 401/403 RBAC and executes role/status/organizer actions."""
    admin = create_user(clean_db, username="ui_admin", roles=("player", "admin"))
    org1 = create_user(clean_db, username="ui_org1", roles=("player", "organizer"))
    org2 = create_user(clean_db, username="ui_org2", roles=("player", "organizer"))
    player = create_user(clean_db, username="ui_member", roles=("player",))

    game_id = create_game(clean_db, name="CS2", team_size=5)
    tr_id = create_tournament(
        clean_db,
        game_id=game_id,
        organizer_id=org1["user_id"],
        name="ITU Open Cup",
        status="registration_open",
    )

    admin_token = create_session(clean_db, admin["user_id"])
    player_token = create_session(clean_db, player["user_id"])

    # Guest -> 401, non-admin player -> 403
    assert client.get("/admin/users").status_code == 401
    assert (
        client.get("/admin/users", headers=auth_headers(player_token)).status_code
        == 403
    )

    # Admin -> 200 with Q-01 users, Q-02 blocked organizer, and FR-017 tournament
    page = client.get("/admin/users", headers=auth_headers(admin_token))
    assert page.status_code == 200
    assert b"ui_member" in page.data
    assert b"ui_org1" in page.data
    assert b"ITU Open Cup" in page.data

    # Grant organizer role to player
    grant_resp = client.post(
        f"/admin/users/{player['user_id']}/roles/grant",
        headers=auth_headers(admin_token),
        data={"role": "organizer"},
        follow_redirects=True,
    )
    assert grant_resp.status_code == 200
    assert b"Granted &#39;organizer&#39; role" in grant_resp.data

    # Revoke organizer role from player
    revoke_resp = client.post(
        f"/admin/users/{player['user_id']}/roles/organizer/revoke",
        headers=auth_headers(admin_token),
        follow_redirects=True,
    )
    assert revoke_resp.status_code == 200
    assert b"Revoked &#39;organizer&#39; role" in revoke_resp.data

    # Deactivate then reactivate player
    deact_resp = client.post(
        f"/admin/users/{player['user_id']}/deactivate",
        headers=auth_headers(admin_token),
        follow_redirects=True,
    )
    assert deact_resp.status_code == 200
    assert b"Deactivated &#39;ui_member&#39;" in deact_resp.data

    act_resp = client.post(
        f"/admin/users/{player['user_id']}/activate",
        headers=auth_headers(admin_token),
        follow_redirects=True,
    )
    assert act_resp.status_code == 200
    assert b"re-activated" in act_resp.data

    # Reassign tournament from org1 to org2 (FR-017)
    reassign_resp = client.post(
        f"/admin/tournaments/{tr_id}/organizer",
        headers=auth_headers(admin_token),
        data={"organizer_id": str(org2["user_id"])},
        follow_redirects=True,
    )
    assert reassign_resp.status_code == 200
    assert b"ui_org2" in reassign_resp.data
