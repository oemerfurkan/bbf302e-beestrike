"""System-level tests for app.system.matches (FR-001..FR-010, BS-001..BS-011)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.system import matches as matches_system
from app.system import tournaments as tournaments_system
from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from tests.factories import create_game, create_team, create_user


def _setup_closed_tournament(conn, n_teams: int = 3):
    org = create_user(conn, roles=("player", "organizer"))
    game = create_game(conn, team_size=1)
    tr = tournaments_system.create_tournament(
        conn,
        actor_user_id=org["user_id"],
        game_id=game,
        name="Arena Series",
        start_date="2026-06-01",
        end_date="2026-06-10",
        max_teams=max(4, n_teams),
        prize_pool="1000.00",
    )
    tr_id = tr["tournament_id"]
    tournaments_system.open_registration(conn, tr_id, org["user_id"])

    teams = []
    for idx in range(1, n_teams + 1):
        cap = create_user(conn)
        tid = create_team(conn, game_id=game, captain_id=cap["user_id"])
        reg = tournaments_system.register_team(conn, tr_id, tid, cap["user_id"])
        tournaments_system.approve_registration(
            conn, reg["registration_id"], org["user_id"]
        )
        if idx <= 2:
            tournaments_system.update_seed(
                conn, reg["registration_id"], org["user_id"], idx
            )
        teams.append((tid, cap))

    tournaments_system.close_registration(conn, tr_id, org["user_id"])
    return org, tr_id, teams


@pytest.mark.system
def test_bracket_generation_scheduling_format_locks_and_cancelled_filtering(db_conn):
    org, tr_id, teams = _setup_closed_tournament(db_conn, n_teams=3)
    other_org = create_user(db_conn, roles=("player", "organizer"))

    # Reject bool or unsupported best_of
    with pytest.raises(ValidationError):
        matches_system.generate_bracket(db_conn, tr_id, org["user_id"], best_of=True)  # type: ignore[arg-type]
    with pytest.raises(AuthorizationError):
        matches_system.generate_bracket(db_conn, tr_id, other_org["user_id"], best_of=3)

    res = matches_system.generate_bracket(db_conn, tr_id, org["user_id"], best_of=3)
    assert res["matches_created"] == 3
    assert res["best_of"] == 3

    bracket = matches_system.get_bracket(db_conn, tr_id)
    assert len(bracket) == 3

    # Seed 1 gets a bye in round 1 match 1 and advances to final slot 1
    r1m1, r1m2, final = bracket[0], bracket[1], bracket[2]
    assert r1m1["status"] == "bye"
    assert r1m1["team1_id"] == teams[0][0]
    assert r1m1["team1_seed"] == 1
    assert final["team1_id"] == teams[0][0]
    assert r1m2["status"] == "pending"

    # Scheduling validation (FR-003)
    with pytest.raises(ValidationError):
        matches_system.schedule_match(
            db_conn, r1m2["match_id"], org["user_id"], "not-a-timestamp"
        )
    with pytest.raises(ValidationError):
        matches_system.schedule_match(
            db_conn, r1m2["match_id"], org["user_id"], "2026-05-31T20:00:00Z"
        )
    with pytest.raises(BusinessRuleError):
        matches_system.schedule_match(
            db_conn, r1m1["match_id"], org["user_id"], "2026-06-02T18:00:00Z"
        )

    scheduled = matches_system.schedule_match(
        db_conn, r1m2["match_id"], org["user_id"], "2026-06-02T18:00:00Z"
    )
    assert scheduled["status"] == "scheduled"

    # Format change on round 2 (final) succeeds while round 1 bye target is rejected (FR-010)
    with pytest.raises(BusinessRuleError):
        matches_system.set_round_format(db_conn, r1m1["match_id"], org["user_id"], 5)
    fmt = matches_system.set_round_format(db_conn, final["match_id"], org["user_id"], 5)
    assert fmt["best_of"] == 5

    # Start tournament -> bracket regeneration is now forbidden (BS-006)
    tournaments_system.start_tournament(db_conn, tr_id, org["user_id"])
    with pytest.raises(BusinessRuleError):
        matches_system.generate_bracket(db_conn, tr_id, org["user_id"], best_of=1)

    # Upcoming matches includes pending/scheduled matches of ongoing tournament
    upcoming = matches_system.get_upcoming_matches(db_conn, tournament_id=tr_id)
    assert len(upcoming) == 2

    # Team path works (FR-001)
    path = matches_system.get_team_path(db_conn, tr_id, teams[0][0])
    assert [p["round_no"] for p in path] == [1, 2]

    # Once tournament is cancelled, upcoming matches MUST NOT leak snapshot matches
    tournaments_system.cancel_tournament(
        db_conn, tr_id, org["user_id"], note="Cancelled"
    )
    assert matches_system.get_upcoming_matches(db_conn, tournament_id=tr_id) == []


@pytest.mark.system
def test_captain_reports_conflicts_confirm_reject_and_result_correction(db_conn):
    org, tr_id, teams = _setup_closed_tournament(db_conn, n_teams=4)
    other_org = create_user(db_conn, roles=("player", "organizer"))
    outsider = create_user(db_conn)

    matches_system.generate_bracket(db_conn, tr_id, org["user_id"], best_of=3)
    tournaments_system.start_tournament(db_conn, tr_id, org["user_id"])

    bracket = matches_system.get_bracket(db_conn, tr_id)
    m1, m2, final = bracket[0], bracket[1], bracket[2]

    cap_by_team = {tid: cap["user_id"] for tid, cap in teams}
    t1_id, t2_id = m1["team1_id"], m1["team2_id"]
    t3_id, t4_id = m2["team1_id"], m2["team2_id"]

    # Non-captain cannot submit report (delegates to teams_system.get_team_captain_id)
    with pytest.raises(AuthorizationError):
        matches_system.submit_report(
            db_conn,
            m1["match_id"],
            outsider["user_id"],
            reporting_team_id=t1_id,
            team1_score=2,
            team2_score=0,
            winner_team_id=t1_id,
        )

    # Negative score and draw raise ValidationError (NOT DB 500)
    with pytest.raises(ValidationError):
        matches_system.submit_report(
            db_conn,
            m1["match_id"],
            cap_by_team[t1_id],
            reporting_team_id=t1_id,
            team1_score=2,
            team2_score=-1,
            winner_team_id=t1_id,
        )
    with pytest.raises(ValidationError):
        matches_system.submit_report(
            db_conn,
            m1["match_id"],
            cap_by_team[t1_id],
            reporting_team_id=t1_id,
            team1_score=2,
            team2_score=2,
            winner_team_id=t1_id,
        )

    # Both captains submit conflicting reports
    rep1 = matches_system.submit_report(
        db_conn,
        m1["match_id"],
        cap_by_team[t1_id],
        reporting_team_id=t1_id,
        team1_score=2,
        team2_score=1,
        winner_team_id=t1_id,
    )
    # Duplicate pending report from same team -> ConflictError (BS-009)
    with pytest.raises(ConflictError):
        matches_system.submit_report(
            db_conn,
            m1["match_id"],
            cap_by_team[t1_id],
            reporting_team_id=t1_id,
            team1_score=2,
            team2_score=0,
            winner_team_id=t1_id,
        )

    rep2 = matches_system.submit_report(
        db_conn,
        m1["match_id"],
        cap_by_team[t2_id],
        reporting_team_id=t2_id,
        team1_score=0,
        team2_score=2,
        winner_team_id=t2_id,
    )

    # Pending report locks round 1 format change (BS-011 / FR-010)
    with pytest.raises(BusinessRuleError, match="pending report"):
        matches_system.set_round_format(db_conn, m2["match_id"], org["user_id"], 5)

    # Needs review flags conflict=True; another organizer cannot filter by this tournament
    with pytest.raises(AuthorizationError):
        matches_system.get_matches_needing_review(
            db_conn, other_org["user_id"], tournament_id=tr_id
        )
    queue = matches_system.get_matches_needing_review(
        db_conn, org["user_id"], tournament_id=tr_id
    )
    assert len(queue) == 1
    assert queue[0]["conflict"] is True
    assert queue[0]["pending_reports"] == 2

    # Confirm rep1 -> advances t1_id and closes rep2 (FR-008, BS-009)
    matches_system.confirm_report(db_conn, rep1["report_id"], org["user_id"])
    reports_after = matches_system.list_reports(db_conn, m1["match_id"], org["user_id"])
    status_by_id = {r["report_id"]: r["status"] for r in reports_after}
    assert status_by_id[rep1["report_id"]] == "confirmed"
    assert status_by_id[rep2["report_id"]] == "closed"

    # Enter direct result on m2 -> advances t3_id to final slot 2
    matches_system.enter_result(
        db_conn,
        m2["match_id"],
        org["user_id"],
        team1_score=2,
        team2_score=0,
        winner_team_id=t3_id,
    )

    # Submit a pending report on the final, then correct m1's winner to t2_id (FR-009)
    final_rep = matches_system.submit_report(
        db_conn,
        final["match_id"],
        cap_by_team[t1_id],
        reporting_team_id=t1_id,
        team1_score=2,
        team2_score=0,
        winner_team_id=t1_id,
    )

    # Correct m1 to t2_id -> final slot 1 updates to t2_id AND final_rep is closed!
    matches_system.enter_result(
        db_conn,
        m1["match_id"],
        org["user_id"],
        team1_score=1,
        team2_score=2,
        winner_team_id=t2_id,
    )
    updated_bracket = matches_system.get_bracket(db_conn, tr_id)
    assert updated_bracket[2]["team1_id"] == t2_id
    final_reports = matches_system.list_reports(
        db_conn, final["match_id"], org["user_id"]
    )
    assert final_reports[0]["report_id"] == final_rep["report_id"]
    assert final_reports[0]["status"] == "closed"

    # Once final is scheduled in the past (started per BS-005), m1 cannot be corrected anymore
    with db_conn.cursor() as cur:
        past = datetime.now(timezone.utc) - timedelta(minutes=5)
        cur.execute(
            "UPDATE matches SET scheduled_at = %s, status = 'scheduled' WHERE match_id = %s",
            (past, final["match_id"]),
        )
    with pytest.raises(BusinessRuleError, match="already started"):
        matches_system.enter_result(
            db_conn,
            m1["match_id"],
            org["user_id"],
            team1_score=2,
            team2_score=0,
            winner_team_id=t1_id,
        )
