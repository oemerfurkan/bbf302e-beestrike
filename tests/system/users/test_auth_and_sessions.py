"""System tests for users auth and session lifecycle (FR-003..FR-009, BS-012..BS-018)."""
from __future__ import annotations

import pytest

from app.system import users as users_system
from app.system.core.errors import (
    AuthenticationError,
    ConflictError,
    ValidationError,
)


@pytest.mark.system
def test_register_and_login_case_insensitive(db_conn):
    created = users_system.register_user(
        db_conn,
        username="OmerPlayer",
        email="Omer@BeeStrike.Local",
        password="OldPassword123!",
    )
    assert created["username"] == "OmerPlayer"
    assert created["is_active"] is True
    assert created["roles"] == ["player"]

    with pytest.raises(ConflictError, match="Username"):
        users_system.register_user(
            db_conn, "omerplayer", "other@beestrike.local", "Password123!"
        )
    with pytest.raises(ConflictError, match="Email"):
        users_system.register_user(
            db_conn, "other_user", "omer@beestrike.local", "Password123!"
        )

    logged_in = users_system.login_user(
        db_conn,
        username="OMER@BEESTRIKE.LOCAL",
        password="OldPassword123!",
        ip_address="127.0.0.1",
        user_agent="pytest-agent",
    )
    assert logged_in["token"]
    assert logged_in["user"]["user_id"] == created["user_id"]
    assert logged_in["user"]["roles"] == ["player"]
    assert "password_hash" not in logged_in["user"]


@pytest.mark.system
def test_change_password_closes_all_open_sessions_with_password_changed_reason(db_conn):
    """FR-009 & BS-013: password change must atomically close all open sessions of the user."""
    user = users_system.register_user(
        db_conn, "pw_user", "pw@beestrike.local", "InitialPass123!"
    )
    other = users_system.register_user(
        db_conn, "other_user", "other@beestrike.local", "OtherPass123!"
    )

    s1 = users_system.login_user(db_conn, "pw_user", "InitialPass123!")
    s2 = users_system.login_user(db_conn, "pw_user", "InitialPass123!")
    s_logged_out = users_system.login_user(db_conn, "pw_user", "InitialPass123!")
    users_system.logout_session(db_conn, s_logged_out["token"])

    other_session = users_system.login_user(db_conn, "other_user", "OtherPass123!")

    # Change password -> must close the 2 open sessions of pw_user
    closed_count = users_system.change_password(
        db_conn,
        user_id=user["user_id"],
        current_password="InitialPass123!",
        new_password="BrandNewPass456!",
    )
    assert closed_count == 2

    # Verify DB state of all sessions for pw_user
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT session_id, ended_at, end_reason
            FROM user_sessions
            WHERE user_id = %s
            ORDER BY session_id ASC
            """,
            (user["user_id"],),
        )
        rows = {row["session_id"]: row for row in cur.fetchall()}

    assert rows[s1["session"]["session_id"]]["ended_at"] is not None
    assert rows[s1["session"]["session_id"]]["end_reason"] == "password_changed"
    assert rows[s2["session"]["session_id"]]["ended_at"] is not None
    assert rows[s2["session"]["session_id"]]["end_reason"] == "password_changed"
    # Previously logged-out session must retain its original 'logout' reason
    assert rows[s_logged_out["session"]["session_id"]]["end_reason"] == "logout"

    # Both old tokens are now invalid
    assert users_system.validate_and_touch_session(db_conn, s1["token"]) is None
    assert users_system.validate_and_touch_session(db_conn, s2["token"]) is None
    assert users_system.list_user_active_sessions(db_conn, user["user_id"]) == []

    # Other user's session is completely unaffected
    validated_other = users_system.validate_and_touch_session(
        db_conn, other_session["token"]
    )
    assert validated_other is not None
    assert validated_other["user_id"] == other["user_id"]

    # Old password fails; new password succeeds
    with pytest.raises(AuthenticationError):
        users_system.login_user(db_conn, "pw_user", "InitialPass123!")
    re_login = users_system.login_user(db_conn, "pw_user", "BrandNewPass456!")
    assert re_login["user"]["user_id"] == user["user_id"]


@pytest.mark.system
def test_change_password_failure_does_not_close_sessions(db_conn):
    user = users_system.register_user(
        db_conn, "pw_fail_user", "pwfail@beestrike.local", "ValidPass123!"
    )
    session = users_system.login_user(db_conn, "pw_fail_user", "ValidPass123!")

    with pytest.raises(AuthenticationError):
        users_system.change_password(
            db_conn, user["user_id"], "WrongCurrent!", "NewValidPass456!"
        )
    with pytest.raises(ValidationError):
        users_system.change_password(
            db_conn, user["user_id"], "ValidPass123!", "short"
        )
    with pytest.raises(ValidationError):
        users_system.change_password(
            db_conn, user["user_id"], "ValidPass123!", "ValidPass123!"
        )

    # Session must still be active
    assert users_system.validate_and_touch_session(db_conn, session["token"]) is not None


@pytest.mark.system
def test_session_expiry_and_own_session_closing(db_conn):
    user = users_system.register_user(
        db_conn, "sess_user", "sess@beestrike.local", "Password123!"
    )
    other = users_system.register_user(
        db_conn, "sess_other", "sessother@beestrike.local", "Password123!"
    )
    active = users_system.login_user(db_conn, "sess_user", "Password123!")
    stale = users_system.login_user(db_conn, "sess_user", "Password123!")

    with db_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE user_sessions
            SET created_at = now() - INTERVAL '45 minutes',
                last_seen_at = now() - INTERVAL '40 minutes'
            WHERE session_id = %s
            """,
            (stale["session"]["session_id"],),
        )

    # Stale session fails validation and is marked expired
    assert users_system.validate_and_touch_session(db_conn, stale["token"]) is None
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT end_reason FROM user_sessions WHERE session_id = %s",
            (stale["session"]["session_id"],),
        )
        assert cur.fetchone()["end_reason"] == "expired"

    # IDOR check: another user cannot close active session
    assert (
        users_system.close_user_session(
            db_conn, other["user_id"], active["session"]["session_id"]
        )
        is False
    )

    # FR-005: open-but-expired session cannot be closed as 'logout'; must be marked 'expired'
    stale2 = users_system.login_user(db_conn, "sess_user", "Password123!")
    with db_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE user_sessions
            SET created_at = now() - INTERVAL '45 minutes',
                last_seen_at = now() - INTERVAL '40 minutes'
            WHERE session_id = %s
            """,
            (stale2["session"]["session_id"],),
        )
    assert (
        users_system.close_user_session(
            db_conn, user["user_id"], stale2["session"]["session_id"]
        )
        is False
    )
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT ended_at, end_reason FROM user_sessions WHERE session_id = %s",
            (stale2["session"]["session_id"],),
        )
        row = cur.fetchone()
        assert row["ended_at"] is not None
        assert row["end_reason"] == "expired"

    assert (
        users_system.close_user_session(
            db_conn, user["user_id"], active["session"]["session_id"]
        )
        is True
    )
