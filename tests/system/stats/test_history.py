"""System integration tests for tournament history & status timeline (FR-002, BS-005)."""

from __future__ import annotations

from datetime import datetime, timezone

import psycopg
import pytest

from app.system.core.errors import NotFoundError, ValidationError
from app.system.stats import (
    finish_tournament_and_record_placements,
    get_tournament_status_history,
    list_tournament_history,
    record_status_change,
    validate_status_note,
)
from tests.factories import (
    add_status_history,
    create_four_team_completed_bracket,
    create_game,
    create_team,
    create_tournament,
    create_user,
)


@pytest.mark.system
def test_status_history_returns_chronological_timeline(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    game_id = create_game(db_conn)
    tr_id = create_tournament(
        db_conn,
        game_id=game_id,
        organizer_id=org["user_id"],
        status="draft",
        record_initial_history=False,
    )
    add_status_history(
        db_conn,
        tournament_id=tr_id,
        old_status=None,
        new_status="draft",
        changed_by=org["user_id"],
        changed_at=datetime(2026, 5, 1, 10, 0, tzinfo=timezone.utc),
    )
    add_status_history(
        db_conn,
        tournament_id=tr_id,
        old_status="draft",
        new_status="registration_open",
        changed_by=org["user_id"],
        changed_at=datetime(2026, 5, 2, 10, 0, tzinfo=timezone.utc),
    )
    add_status_history(
        db_conn,
        tournament_id=tr_id,
        old_status="registration_open",
        new_status="cancelled",
        changed_by=org["user_id"],
        changed_at=datetime(2026, 5, 3, 10, 0, tzinfo=timezone.utc),
        note="Insufficient teams",
    )

    timeline = get_tournament_status_history(db_conn, tr_id)
    assert [(r["old_status"], r["new_status"]) for r in timeline] == [
        (None, "draft"),
        ("draft", "registration_open"),
        ("registration_open", "cancelled"),
    ]
    assert timeline[-1]["note"] == "Insufficient teams"
    assert timeline[-1]["changed_by_username"] == org["username"]


@pytest.mark.system
def test_list_tournament_history_filters_past_tournaments_with_champion(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    players = [create_user(db_conn) for _ in range(4)]
    game1 = create_game(db_conn, name="Valorant Test", team_size=1)
    game2 = create_game(db_conn, name="CS2 Test", team_size=1)
    teams = [
        create_team(
            db_conn,
            game_id=game1,
            captain_id=p["user_id"],
            name=f"VTeam {i}",
            tag=f"VT{i}",
        )
        for i, p in enumerate(players)
    ]

    finished_id = create_four_team_completed_bracket(
        db_conn,
        game_id=game1,
        organizer_id=org["user_id"],
        team_ids=teams,
        tournament_name="Finished Cup",
    )
    finish_tournament_and_record_placements(db_conn, finished_id, org["user_id"])

    cancelled_id = create_tournament(
        db_conn,
        game_id=game2,
        organizer_id=org["user_id"],
        name="Cancelled Cup",
        status="cancelled",
    )
    # Ongoing tournament must NOT appear in past history.
    create_tournament(
        db_conn,
        game_id=game1,
        organizer_id=org["user_id"],
        name="Active Cup",
        status="ongoing",
    )

    all_past = list_tournament_history(db_conn)
    assert {r["tournament_id"] for r in all_past} == {finished_id, cancelled_id}

    only_finished = list_tournament_history(db_conn, game_id=game1, status="finished")
    assert len(only_finished) == 1
    assert only_finished[0]["champion_team_name"] == "VTeam 0"
    assert only_finished[0]["ended_at"] is not None

    only_cancelled = list_tournament_history(db_conn, status="cancelled")
    assert len(only_cancelled) == 1
    assert only_cancelled[0]["champion_team_id"] is None


@pytest.mark.system
def test_history_rejects_invalid_status_and_missing_tournament(db_conn):
    with pytest.raises(ValidationError):
        list_tournament_history(db_conn, status="ongoing")

    with pytest.raises(NotFoundError):
        get_tournament_status_history(db_conn, -999)


@pytest.mark.system
def test_status_history_schema_enforces_old_status_domain(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    game_id = create_game(db_conn)
    tr_id = create_tournament(
        db_conn, game_id=game_id, organizer_id=org["user_id"], status="draft"
    )

    with pytest.raises(psycopg.errors.CheckViolation):
        with db_conn.transaction():
            add_status_history(
                db_conn,
                tournament_id=tr_id,
                old_status="invalid_status",
                new_status="registration_open",
                changed_by=org["user_id"],
            )


@pytest.mark.system
def test_validate_status_note_normalizes_and_rejects_invalid_values():
    assert validate_status_note(None) is None
    assert validate_status_note("   ") is None
    assert validate_status_note("  Ready to go  ") == "Ready to go"
    assert validate_status_note("a" * 300) == "a" * 300

    with pytest.raises(ValidationError, match="string"):
        validate_status_note(123)  # type: ignore[arg-type]

    with pytest.raises(ValidationError, match="300"):
        validate_status_note("a" * 301)


@pytest.mark.system
def test_record_status_change_validates_transitions_and_persists(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    game_id = create_game(db_conn)
    tr_id = create_tournament(
        db_conn,
        game_id=game_id,
        organizer_id=org["user_id"],
        status="draft",
        record_initial_history=False,
    )

    with pytest.raises(ValidationError, match="Invalid tournament status"):
        record_status_change(
            db_conn,
            tournament_id=tr_id,
            old_status=None,
            new_status="bogus",
            changed_by=org["user_id"],
        )

    with pytest.raises(ValidationError, match="Invalid previous tournament status"):
        record_status_change(
            db_conn,
            tournament_id=tr_id,
            old_status="bogus",
            new_status="draft",
            changed_by=org["user_id"],
        )

    with pytest.raises(ValidationError, match="must change"):
        record_status_change(
            db_conn,
            tournament_id=tr_id,
            old_status="draft",
            new_status="draft",
            changed_by=org["user_id"],
        )

    with pytest.raises(ValidationError, match="300"):
        record_status_change(
            db_conn,
            tournament_id=tr_id,
            old_status=None,
            new_status="draft",
            changed_by=org["user_id"],
            note="x" * 301,
        )

    history_id = record_status_change(
        db_conn,
        tournament_id=tr_id,
        old_status=None,
        new_status="draft",
        changed_by=org["user_id"],
        note="  Opened event  ",
    )
    assert isinstance(history_id, int)
    timeline = get_tournament_status_history(db_conn, tr_id)
    assert len(timeline) == 1
    assert timeline[0]["history_id"] == history_id
    assert timeline[0]["note"] == "Opened event"
