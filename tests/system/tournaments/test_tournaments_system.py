"""System-level tests for app.system.tournaments (FR-001..FR-012, BS-001..BS-011)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.system import matches as matches_system
from app.system import stats as stats_system
from app.system import tournaments as tournaments_system
from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from tests.factories import (
    add_team_member,
    create_game,
    create_team,
    create_user,
)


def _make_full_team(conn, game_id: int, team_size: int = 2) -> tuple[int, dict]:
    captain = create_user(conn)
    team_id = create_team(conn, game_id=game_id, captain_id=captain["user_id"])
    for _ in range(team_size - 1):
        member = create_user(conn)
        add_team_member(conn, team_id=team_id, user_id=member["user_id"])
    return team_id, captain


@pytest.mark.system
def test_create_update_and_filter_tournaments(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    other_org = create_user(db_conn, roles=("player", "organizer"))
    game1 = create_game(db_conn, team_size=2)
    game2 = create_game(db_conn, team_size=2)

    # Validation errors
    with pytest.raises(ValidationError):
        tournaments_system.create_tournament(
            db_conn,
            actor_user_id=org["user_id"],
            game_id=game1,
            name="Bad Dates",
            start_date="2026-06-10",
            end_date="2026-06-05",
            max_teams=4,
        )
    with pytest.raises(ValidationError):
        tournaments_system.create_tournament(
            db_conn,
            actor_user_id=org["user_id"],
            game_id=game1,
            name="Long Desc",
            description="x" * 1001,
            start_date="2026-06-01",
            end_date="2026-06-05",
            max_teams=4,
        )

    tr = tournaments_system.create_tournament(
        db_conn,
        actor_user_id=org["user_id"],
        game_id=game1,
        name="Summer Cup",
        description="Initial desc",
        start_date="2026-06-01",
        end_date="2026-06-05",
        max_teams=4,
        prize_pool="500.00",
    )
    assert tr["status"] == "draft"
    assert tr["prize_pool"] == Decimal("500.00")

    # Initial status history recorded via stats module (BS-005)
    timeline = stats_system.get_tournament_status_history(db_conn, tr["tournament_id"])
    assert len(timeline) == 1
    assert timeline[0]["old_status"] is None
    assert timeline[0]["new_status"] == "draft"

    # Update draft including game_id and clearing description (FR-003)
    with pytest.raises(AuthorizationError):
        tournaments_system.update_tournament(
            db_conn, tr["tournament_id"], other_org["user_id"], name="Hijack"
        )

    updated = tournaments_system.update_tournament(
        db_conn,
        tr["tournament_id"],
        org["user_id"],
        game_id=game2,
        name="Summer Cup v2",
        description=None,
        max_teams=8,
    )
    assert updated["game_id"] == game2
    assert updated["name"] == "Summer Cup v2"
    assert updated["description"] is None
    assert updated["max_teams"] == 8

    # Filter & invalid filter validation (FR-001)
    found = tournaments_system.list_tournaments(
        db_conn,
        game_id=game2,
        status="draft",
        start_date="2026-06-01",
        end_date="2026-06-05",
    )
    assert [t["tournament_id"] for t in found] == [tr["tournament_id"]]

    with pytest.raises(ValidationError):
        tournaments_system.list_tournaments(db_conn, status="not_a_status")
    with pytest.raises(ValidationError):
        tournaments_system.list_tournaments(db_conn, start_date="not-a-date")

    # Opening registration locks draft edits
    tournaments_system.open_registration(
        db_conn, tr["tournament_id"], org["user_id"], note="Doors open"
    )
    with pytest.raises(BusinessRuleError):
        tournaments_system.update_tournament(
            db_conn, tr["tournament_id"], org["user_id"], name="Too late"
        )


@pytest.mark.system
def test_registration_lifecycle_eligibility_and_audit_trail(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    other_org = create_user(db_conn, roles=("player", "organizer"))
    outsider = create_user(db_conn)
    game = create_game(db_conn, team_size=2)
    other_game = create_game(db_conn, team_size=2)

    tr = tournaments_system.create_tournament(
        db_conn,
        actor_user_id=org["user_id"],
        game_id=game,
        name="Qualifiers",
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 3),
        max_teams=2,
    )
    tr_id = tr["tournament_id"]
    tournaments_system.open_registration(db_conn, tr_id, org["user_id"])

    t1, c1 = _make_full_team(db_conn, game, team_size=2)
    t2, c2 = _make_full_team(db_conn, game, team_size=2)
    t3, c3 = _make_full_team(db_conn, game, team_size=2)
    t_wrong_game, c_wg = _make_full_team(db_conn, other_game, team_size=2)

    # Incomplete roster team
    c_inc = create_user(db_conn)
    t_inc = create_team(db_conn, game_id=game, captain_id=c_inc["user_id"])

    # Disbanded team
    c_dis = create_user(db_conn)
    t_dis = create_team(
        db_conn, game_id=game, captain_id=c_dis["user_id"], status="disbanded"
    )

    # FR-011 eligible checks
    with pytest.raises(AuthorizationError):
        tournaments_system.list_eligible_tournaments(db_conn, t1, outsider["user_id"])
    with pytest.raises(BusinessRuleError):
        tournaments_system.list_eligible_tournaments(db_conn, t_dis, c_dis["user_id"])
    assert (
        tournaments_system.list_eligible_tournaments(db_conn, t_inc, c_inc["user_id"])
        == []
    )

    eligible_t1 = tournaments_system.list_eligible_tournaments(
        db_conn, t1, c1["user_id"]
    )
    assert len(eligible_t1) == 1
    assert eligible_t1[0]["tournament_id"] == tr_id
    assert eligible_t1[0]["remaining_slots"] == 2

    # FR-006 register validations
    with pytest.raises(AuthorizationError):
        tournaments_system.register_team(db_conn, tr_id, t1, outsider["user_id"])
    with pytest.raises(BusinessRuleError):
        tournaments_system.register_team(db_conn, tr_id, t_inc, c_inc["user_id"])
    with pytest.raises(BusinessRuleError):
        tournaments_system.register_team(db_conn, tr_id, t_wrong_game, c_wg["user_id"])

    r1 = tournaments_system.register_team(db_conn, tr_id, t1, c1["user_id"])
    with pytest.raises(ConflictError):
        tournaments_system.register_team(db_conn, tr_id, t1, c1["user_id"])

    # Already registered -> excluded from eligible list
    assert (
        tournaments_system.list_eligible_tournaments(db_conn, t1, c1["user_id"]) == []
    )

    # FR-007 withdraw: captain-only, leaves decided_by/decided_at NULL (BS-010)
    r3 = tournaments_system.register_team(db_conn, tr_id, t3, c3["user_id"])
    with pytest.raises(AuthorizationError):
        tournaments_system.withdraw_registration(
            db_conn, r3["registration_id"], c1["user_id"]
        )

    withdrawn = tournaments_system.withdraw_registration(
        db_conn, r3["registration_id"], c3["user_id"]
    )
    assert withdrawn["status"] == "withdrawn"
    assert withdrawn["decided_by"] is None
    assert withdrawn["decided_at"] is None

    # FR-008 approve & reject (organizer* only)
    with pytest.raises(AuthorizationError):
        tournaments_system.approve_registration(
            db_conn, r1["registration_id"], other_org["user_id"]
        )

    app1 = tournaments_system.approve_registration(
        db_conn, r1["registration_id"], org["user_id"]
    )
    assert app1["status"] == "approved"
    assert app1["decided_by"] == org["user_id"]
    assert app1["decided_at"] is not None

    # Approved registration cannot be withdrawn by captain
    with pytest.raises(BusinessRuleError):
        tournaments_system.withdraw_registration(
            db_conn, r1["registration_id"], c1["user_id"]
        )

    # Cannot close while pending registration exists
    r2 = tournaments_system.register_team(db_conn, tr_id, t2, c2["user_id"])
    with pytest.raises(BusinessRuleError):
        tournaments_system.close_registration(db_conn, tr_id, org["user_id"])

    tournaments_system.approve_registration(
        db_conn, r2["registration_id"], org["user_id"]
    )

    # Tournament is now full (max_teams=2): another eligible team sees 0 eligible tournaments
    t4, c4 = _make_full_team(db_conn, game, team_size=2)
    assert (
        tournaments_system.list_eligible_tournaments(db_conn, t4, c4["user_id"]) == []
    )

    # FR-010 overview counts & remaining slots
    overview = tournaments_system.list_registrations(db_conn, tr_id, org["user_id"])
    assert overview["max_teams"] == 2
    assert overview["remaining_slots"] == 0
    assert overview["counts"] == {
        "pending": 0,
        "approved": 2,
        "rejected": 0,
        "withdrawn": 1,
        "total": 3,
    }
    assert len(overview["registrations"]) == 3


@pytest.mark.system
def test_start_tournament_requires_fresh_bracket_after_seed_change_or_fr012(db_conn):
    org = create_user(db_conn, roles=("player", "organizer"))
    game = create_game(db_conn, team_size=1)

    tr = tournaments_system.create_tournament(
        db_conn,
        actor_user_id=org["user_id"],
        game_id=game,
        name="Fresh Bracket Cup",
        start_date="2026-08-01",
        end_date="2026-08-03",
        max_teams=4,
    )
    tr_id = tr["tournament_id"]
    tournaments_system.open_registration(db_conn, tr_id, org["user_id"])

    t1, c1 = _make_full_team(db_conn, game, team_size=1)
    t2, c2 = _make_full_team(db_conn, game, team_size=1)
    t3, c3 = _make_full_team(db_conn, game, team_size=1)

    r1 = tournaments_system.register_team(db_conn, tr_id, t1, c1["user_id"])
    r2 = tournaments_system.register_team(db_conn, tr_id, t2, c2["user_id"])
    r3 = tournaments_system.register_team(db_conn, tr_id, t3, c3["user_id"])

    tournaments_system.approve_registration(
        db_conn, r1["registration_id"], org["user_id"]
    )
    tournaments_system.approve_registration(
        db_conn, r2["registration_id"], org["user_id"]
    )
    tournaments_system.approve_registration(
        db_conn, r3["registration_id"], org["user_id"]
    )

    tournaments_system.update_seed(db_conn, r1["registration_id"], org["user_id"], 1)
    tournaments_system.update_seed(db_conn, r2["registration_id"], org["user_id"], 2)
    tournaments_system.close_registration(db_conn, tr_id, org["user_id"])

    # Cannot start before bracket exists
    with pytest.raises(BusinessRuleError, match="bracket"):
        tournaments_system.start_tournament(db_conn, tr_id, org["user_id"])

    # Generate bracket with seed 1 = t1, seed 2 = t2
    matches_system.generate_bracket(db_conn, tr_id, org["user_id"], best_of=3)

    # Swap seeds in registration_closed -> bracket is now stale (FR-004 / FR-009)
    tournaments_system.update_seed(db_conn, r1["registration_id"], org["user_id"], None)
    tournaments_system.update_seed(db_conn, r2["registration_id"], org["user_id"], 1)
    tournaments_system.update_seed(db_conn, r1["registration_id"], org["user_id"], 2)

    with pytest.raises(BusinessRuleError, match="seed"):
        tournaments_system.start_tournament(db_conn, tr_id, org["user_id"])

    # Regenerate bracket -> now start succeeds!
    matches_system.generate_bracket(db_conn, tr_id, org["user_id"], best_of=3)

    # Also verify FR-012 withdrawal invalidates bracket until regenerated
    withdrawn_cnt = tournaments_system.withdraw_team_prestart_registrations(db_conn, t3)
    assert withdrawn_cnt == 1
    with pytest.raises(BusinessRuleError, match="out of date"):
        tournaments_system.start_tournament(db_conn, tr_id, org["user_id"])

    matches_system.generate_bracket(db_conn, tr_id, org["user_id"], best_of=3)
    started = tournaments_system.start_tournament(
        db_conn, tr_id, org["user_id"], note="Bracket locked"
    )
    assert started["status"] == "ongoing"

    # Cancel records note in history (FR-005)
    cancelled = tournaments_system.cancel_tournament(
        db_conn, tr_id, org["user_id"], note="Server outage"
    )
    assert cancelled["status"] == "cancelled"
    timeline = stats_system.get_tournament_status_history(db_conn, tr_id)
    assert timeline[-1]["old_status"] == "ongoing"
    assert timeline[-1]["new_status"] == "cancelled"
    assert timeline[-1]["note"] == "Server outage"
