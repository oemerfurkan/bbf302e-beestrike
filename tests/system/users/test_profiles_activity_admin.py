"""System tests for player profiles, activity feed (Q-03), and admin ops (Q-01, Q-02)."""
from __future__ import annotations

import pytest

from app.system import users as users_system
from app.system.core.errors import BusinessRuleError, ConflictError
from tests.factories import (
    add_team_member,
    create_game,
    create_team,
    create_tournament,
    create_user,
)


@pytest.mark.system
def test_profile_upsert_and_duplicate_gamertag(db_conn):
    u1 = create_user(db_conn)
    u2 = create_user(db_conn)

    assert users_system.get_player_profile(db_conn, u1["user_id"]) is None

    created = users_system.upsert_player_profile(
        db_conn,
        user_id=u1["user_id"],
        gamertag="OmerClutch",
        country_code="tr",
        birth_date="2002-05-15",
        bio="IGL player",
    )
    assert created["gamertag"] == "OmerClutch"
    assert created["country_code"] == "TR"

    updated = users_system.upsert_player_profile(
        db_conn,
        user_id=u1["user_id"],
        gamertag="OmerClutch",
        country_code="US",
        bio="Updated bio",
    )
    assert updated["country_code"] == "US"
    assert updated["bio"] == "Updated bio"

    with pytest.raises(ConflictError):
        users_system.upsert_player_profile(
            db_conn, user_id=u2["user_id"], gamertag="OmerClutch"
        )


@pytest.mark.system
def test_admin_guards_roles_and_deactivation(db_conn):
    admin = create_user(db_conn, roles=("player", "admin"))
    organizer = create_user(db_conn, roles=("player", "organizer"))
    captain = create_user(db_conn, roles=("player",))
    member = create_user(db_conn, roles=("player",))

    game_id = create_game(db_conn, name="CS2", team_size=5)
    team_id = create_team(
        db_conn,
        game_id=game_id,
        captain_id=captain["user_id"],
    )
    add_team_member(db_conn, team_id=team_id, user_id=member["user_id"])
    tournament_id = create_tournament(
        db_conn,
        game_id=game_id,
        organizer_id=organizer["user_id"],
        status="registration_open",
    )

    # Last active admin cannot be deactivated or lose admin role
    with pytest.raises(BusinessRuleError, match="last active admin"):
        users_system.deactivate_user(db_conn, admin["user_id"])
    with pytest.raises(BusinessRuleError, match="last active admin"):
        users_system.revoke_role(db_conn, admin["user_id"], "admin")

    # Organizer with unfinished tournament appears in Q-02 and is blocked
    blocked = users_system.list_blocked_organizers(db_conn)
    assert len(blocked) == 1
    assert blocked[0]["user_id"] == organizer["user_id"]
    assert blocked[0]["unfinished_tournaments"] == 1
    assert blocked[0]["active_admin_count"] == 1

    with pytest.raises(BusinessRuleError, match="unfinished tournaments"):
        users_system.deactivate_user(db_conn, organizer["user_id"])

    # Grant organizer to admin, reassign tournament, then revoke organizer
    users_system.grant_role(db_conn, admin["user_id"], "organizer", admin["user_id"])
    reassigned = users_system.reassign_tournament_organizer(
        db_conn, tournament_id, admin["user_id"]
    )
    assert reassigned["organizer_id"] == admin["user_id"]
    users_system.revoke_role(db_conn, organizer["user_id"], "organizer")

    # Deactivating captain transfers captaincy to longest-standing member
    summary = users_system.deactivate_user(db_conn, captain["user_id"])
    assert summary["user"]["is_active"] is False
    assert summary["teams_transferred"] == [
        {"team_id": team_id, "new_captain_id": member["user_id"]}
    ]

    # Q-01 admin list reflects active/inactive filtering
    inactive_rows = users_system.list_users_for_admin(db_conn, is_active=False)
    assert [r["user_id"] for r in inactive_rows] == [captain["user_id"]]

    # Re-activating user restores active flag
    reactivated = users_system.activate_user(db_conn, captain["user_id"])
    assert reactivated["is_active"] is True
    assert reactivated["deactivated_at"] is None


@pytest.mark.system
def test_deactivate_solo_captain_rejects_incoming_and_outgoing_join_requests(db_conn):
    """FR-015 & teams.md FR-014: reject pending join_requests on solo team disband and for user."""
    solo_captain = create_user(db_conn, roles=("player",))
    applicant = create_user(db_conn, roles=("player",))
    other_captain = create_user(db_conn, roles=("player",))

    game1 = create_game(db_conn, name="Valorant", team_size=5)
    game2 = create_game(db_conn, name="League", team_size=5)
    solo_team = create_team(db_conn, game_id=game1, captain_id=solo_captain["user_id"])
    other_team = create_team(db_conn, game_id=game2, captain_id=other_captain["user_id"])

    with db_conn.cursor() as cur:
        # Incoming pending request to solo_captain's team
        cur.execute(
            "INSERT INTO join_requests (team_id, user_id, message) VALUES (%s, %s, 'let me in') RETURNING request_id",
            (solo_team, applicant["user_id"]),
        )
        incoming_req_id = cur.fetchone()["request_id"]
        # Outgoing pending request submitted by solo_captain to another team
        cur.execute(
            "INSERT INTO join_requests (team_id, user_id, message) VALUES (%s, %s, 'want to join') RETURNING request_id",
            (other_team, solo_captain["user_id"]),
        )
        outgoing_req_id = cur.fetchone()["request_id"]

    summary = users_system.deactivate_user(db_conn, solo_captain["user_id"])
    assert summary["teams_disbanded"] == [solo_team]
    assert summary["join_requests_rejected"] == 2

    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT request_id, status, decided_at FROM join_requests WHERE request_id IN (%s, %s)",
            (incoming_req_id, outgoing_req_id),
        )
        rows = {row["request_id"]: row for row in cur.fetchall()}

    assert rows[incoming_req_id]["status"] == "rejected"
    assert rows[incoming_req_id]["decided_at"] is not None
    assert rows[outgoing_req_id]["status"] == "rejected"
    assert rows[outgoing_req_id]["decided_at"] is not None


@pytest.mark.system
def test_reassign_tournament_organizer_rejects_finished_and_cancelled(db_conn):
    """FR-017: finished and cancelled tournaments are frozen and cannot be reassigned."""
    org1 = create_user(db_conn, roles=("player", "organizer"))
    org2 = create_user(db_conn, roles=("player", "organizer"))
    game_id = create_game(db_conn, name="Dota2", team_size=5)

    finished_tr = create_tournament(
        db_conn, game_id=game_id, organizer_id=org1["user_id"], status="finished"
    )
    cancelled_tr = create_tournament(
        db_conn, game_id=game_id, organizer_id=org1["user_id"], status="cancelled"
    )

    with pytest.raises(BusinessRuleError, match="finished or cancelled"):
        users_system.reassign_tournament_organizer(db_conn, finished_tr, org2["user_id"])
    with pytest.raises(BusinessRuleError, match="finished or cancelled"):
        users_system.reassign_tournament_organizer(db_conn, cancelled_tr, org2["user_id"])
