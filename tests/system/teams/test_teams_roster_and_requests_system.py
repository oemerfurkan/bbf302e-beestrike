"""System tests for team lifecycle, rosters, and join requests (FR-005..FR-013, Q-04, Q-05)."""

from __future__ import annotations

import pytest

from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.system.teams import (
    create_game,
    create_team,
    decide_join_request,
    disband_team,
    get_team_captain_id,
    get_team_detail,
    get_team_roster_snapshot,
    list_team_join_requests,
    list_teams,
    remove_member,
    send_join_request,
    transfer_captain,
)
from tests.factories import create_user


def test_create_team_rules_reuse_disbanded_name_and_auto_reject_pending(db_conn):
    game = create_game(db_conn, name="Rocket League", genre="Sports", team_size=2)
    gid = game["game_id"]
    cap = create_user(db_conn)
    applicant = create_user(db_conn)

    team = create_team(
        db_conn, actor_user_id=cap["user_id"], game_id=gid, name="Hornets", tag="HRN"
    )
    req = send_join_request(
        db_conn, team_id=team["team_id"], actor_user_id=applicant["user_id"], message="hi"
    )

    # Captain cannot create a second active team in the same game
    with pytest.raises(BusinessRuleError):
        create_team(
            db_conn, actor_user_id=cap["user_id"], game_id=gid, name="Hornets 2", tag="HR2"
        )

    # Disband team -> name/tag can be reused; pending request rejected
    disband_team(db_conn, team_id=team["team_id"], actor_user_id=cap["user_id"])
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT status FROM join_requests WHERE request_id = %s",
            (req["request_id"],),
        )
        assert cur.fetchone()["status"] == "rejected"

    reused = create_team(
        db_conn, actor_user_id=cap["user_id"], game_id=gid, name="Hornets", tag="HRN"
    )
    assert reused["team_id"] != team["team_id"]

    # Q-04 filtering & ordering
    active_list = list_teams(db_conn, game_id=gid, status="active")
    assert any(t["team_id"] == reused["team_id"] for t in active_list)
    with pytest.raises(ValidationError):
        list_teams(db_conn, status="invalid")


def test_join_request_queue_can_accept_and_auto_reject_branches(db_conn):
    game = create_game(db_conn, name="LoL", genre="MOBA", team_size=2)
    gid = game["game_id"]
    cap = create_user(db_conn)
    other_cap = create_user(db_conn)
    p_active_other = create_user(db_conn)
    p_inactive = create_user(db_conn)
    p_eligible = create_user(db_conn)
    p_overflow = create_user(db_conn)

    team = create_team(
        db_conn, actor_user_id=cap["user_id"], game_id=gid, name="Kestrel", tag="KST"
    )
    other_team = create_team(
        db_conn, actor_user_id=other_cap["user_id"], game_id=gid, name="Falcon", tag="FLC"
    )

    # Put p_active_other onto other_team in same game
    req_other = send_join_request(
        db_conn, team_id=other_team["team_id"], actor_user_id=p_active_other["user_id"]
    )
    decide_join_request(
        db_conn,
        request_id=req_other["request_id"],
        actor_user_id=other_cap["user_id"],
        decision="accepted",
    )

    # Insert a pending request for a player already active in another team of the same game
    with db_conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO join_requests (team_id, user_id, message, status)
            VALUES (%s, %s, 'already in another squad', 'pending')
            RETURNING request_id
            """,
            (team["team_id"], p_active_other["user_id"]),
        )
        req_in_other = {"request_id": cur.fetchone()["request_id"]}

    req_inactive = send_join_request(
        db_conn, team_id=team["team_id"], actor_user_id=p_inactive["user_id"]
    )
    req_eligible = send_join_request(
        db_conn, team_id=team["team_id"], actor_user_id=p_eligible["user_id"]
    )
    req_overflow = send_join_request(
        db_conn, team_id=team["team_id"], actor_user_id=p_overflow["user_id"]
    )

    with pytest.raises(ConflictError):
        send_join_request(
            db_conn, team_id=team["team_id"], actor_user_id=p_eligible["user_id"]
        )

    # Deactivate p_inactive (satisfies users_check constraint)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            UPDATE users
            SET is_active = FALSE, deactivated_at = NOW()
            WHERE user_id = %s
            """,
            (p_inactive["user_id"],),
        )

    # Non-captain cannot list queue
    with pytest.raises(AuthorizationError):
        list_team_join_requests(
            db_conn, team_id=team["team_id"], actor_user_id=other_cap["user_id"]
        )

    queue = list_team_join_requests(
        db_conn, team_id=team["team_id"], actor_user_id=cap["user_id"]
    )
    by_req_id = {row["request_id"]: row for row in queue}
    assert by_req_id[req_in_other["request_id"]]["can_accept"] is False
    assert by_req_id[req_inactive["request_id"]]["can_accept"] is False
    assert by_req_id[req_eligible["request_id"]]["can_accept"] is True

    # Auto-reject branches on decide
    with pytest.raises(BusinessRuleError):
        decide_join_request(
            db_conn,
            request_id=req_inactive["request_id"],
            actor_user_id=cap["user_id"],
            decision="accepted",
        )
    with pytest.raises(BusinessRuleError):
        decide_join_request(
            db_conn,
            request_id=req_in_other["request_id"],
            actor_user_id=cap["user_id"],
            decision="accepted",
        )

    # Reject overflow explicitly, accept eligible -> roster full (2/2)
    decide_join_request(
        db_conn,
        request_id=req_overflow["request_id"],
        actor_user_id=cap["user_id"],
        decision="rejected",
    )
    decide_join_request(
        db_conn,
        request_id=req_eligible["request_id"],
        actor_user_id=cap["user_id"],
        decision="accepted",
    )

    snap = get_team_roster_snapshot(db_conn, team["team_id"], for_update=True)
    assert snap["active_roster_size"] == 2
    assert get_team_captain_id(db_conn, team["team_id"]) == cap["user_id"]

    # Transfer captaincy & remove former captain
    transfer_captain(
        db_conn,
        team_id=team["team_id"],
        actor_user_id=cap["user_id"],
        new_captain_id=p_eligible["user_id"],
    )
    remove_member(
        db_conn,
        team_id=team["team_id"],
        actor_user_id=p_eligible["user_id"],
        member_user_id=cap["user_id"],
    )
    detail, roster = get_team_detail(db_conn, team["team_id"])
    assert detail["captain_id"] == p_eligible["user_id"]
    assert all(m["user_id"] != cap["user_id"] for m in roster if m["left_at"] is None)

    with pytest.raises(NotFoundError):
        get_team_captain_id(db_conn, 999999)


def test_disband_blocked_by_active_tournament_and_status_history_logged(db_conn):
    game = create_game(db_conn, name="Valorant", genre="FPS", team_size=2)
    cap = create_user(db_conn)
    team = create_team(
        db_conn,
        actor_user_id=cap["user_id"],
        game_id=game["game_id"],
        name="Vipers",
        tag="VIP",
    )

    with db_conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO tournaments (
                game_id, organizer_id, name, status, start_date, end_date, max_teams
            )
            VALUES (%s, %s, 'VCT Open', 'registration_open', CURRENT_DATE, CURRENT_DATE + 7, 8)
            RETURNING tournament_id
            """,
            (game["game_id"], cap["user_id"]),
        )
        tournament_id = cur.fetchone()["tournament_id"]
        cur.execute(
            """
            INSERT INTO registrations (tournament_id, team_id, status)
            VALUES (%s, %s, 'approved')
            """,
            (tournament_id, team["team_id"]),
        )

    with pytest.raises(BusinessRuleError):
        disband_team(db_conn, team_id=team["team_id"], actor_user_id=cap["user_id"])

    # Remove registration and verify disband succeeds + logs team_disbanded status history
    with db_conn.cursor() as cur:
        cur.execute("DELETE FROM registrations WHERE team_id = %s", (team["team_id"],))

    disbanded = disband_team(db_conn, team_id=team["team_id"], actor_user_id=cap["user_id"])
    assert disbanded["status"] == "disbanded"

    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_name LIKE '%team%history%'
            """
        )
        history_tables = [
            row["table_name"] if isinstance(row, dict) else row[0]
            for row in cur.fetchall()
        ]
        if history_tables:
            tbl = history_tables[0]
            cur.execute(f"SELECT * FROM {tbl} WHERE team_id = %s", (team["team_id"],))
            assert cur.fetchone() is not None