"""Minimal, deterministic database entity factories for BeeStrike tests.

All helpers accept an explicit ``psycopg.Connection`` (either rollback-isolated
``db_conn`` or autocommit ``clean_db``) and use raw parameterized SQL.
"""

from __future__ import annotations

import hashlib
import itertools
import secrets
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any, Sequence

import psycopg
from werkzeug.security import generate_password_hash

_counter = itertools.count(1)
DEFAULT_TEST_PASSWORD = "TestPass123!"
_DEFAULT_PASSWORD_HASH = generate_password_hash(DEFAULT_TEST_PASSWORD)


def _next_id() -> int:
    return next(_counter)


def create_user(
    conn: psycopg.Connection[Any],
    *,
    username: str | None = None,
    email: str | None = None,
    roles: Sequence[str] = ("player",),
    is_active: bool = True,
    gamertag: str | None = None,
    country_code: str | None = None,
    bootstrap: bool = False,
    granted_by: int | None = None,
) -> dict[str, Any]:
    """Insert a user with the requested roles and optional player profile.

    By default, non-'player' roles receive a non-null ``granted_by`` so regular
    test fixtures can be revoked/deactivated freely; pass ``bootstrap=True`` to
    create a protected initial bootstrap admin (``granted_by = NULL``).
    """
    seq = _next_id()
    uname = username or f"user_{seq}"
    uemail = email or f"{uname}@test.beestrike.local"
    deactivated_at = None if is_active else datetime.now(timezone.utc)

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO users (username, email, password_hash, is_active, deactivated_at)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING user_id, username, email, is_active
            """,
            (uname, uemail, _DEFAULT_PASSWORD_HASH, is_active, deactivated_at),
        )
        user = dict(cur.fetchone())

        for role_name in dict.fromkeys(roles):
            if role_name == "player" or bootstrap:
                granter = None
            else:
                granter = granted_by if granted_by is not None else user["user_id"]
            cur.execute(
                """
                INSERT INTO user_roles (user_id, role_id, granted_by)
                SELECT %s, role_id, %s
                FROM roles
                WHERE role_name = %s
                """,
                (user["user_id"], granter, role_name),
            )

        if gamertag is not None:
            cur.execute(
                """
                INSERT INTO player_profiles (user_id, gamertag, country_code)
                VALUES (%s, %s, %s)
                """,
                (user["user_id"], gamertag, country_code),
            )

    user["roles"] = list(dict.fromkeys(roles))
    return user


def create_session(conn: psycopg.Connection[Any], user_id: int) -> str:
    """Create an active login session for ``user_id`` and return its raw Bearer token."""
    raw_token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO user_sessions (user_id, token_hash)
            VALUES (%s, %s)
            """,
            (user_id, token_hash),
        )
    return raw_token


def auth_headers(raw_token: str) -> dict[str, str]:
    """Return HTTP Authorization header for a raw session token."""
    return {"Authorization": f"Bearer {raw_token}"}


def create_game(
    conn: psycopg.Connection[Any],
    *,
    name: str | None = None,
    genre: str | None = "FPS",
    team_size: int = 5,
) -> int:
    """Insert a game and return its ``game_id``."""
    seq = _next_id()
    gname = name or f"Game {seq}"
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO games (name, genre, team_size)
            VALUES (%s, %s, %s)
            RETURNING game_id
            """,
            (gname, genre, team_size),
        )
        return int(cur.fetchone()["game_id"])


def create_team(
    conn: psycopg.Connection[Any],
    *,
    game_id: int,
    captain_id: int,
    name: str | None = None,
    tag: str | None = None,
    status: str = "active",
    add_captain_membership: bool = True,
    joined_at: datetime | None = None,
) -> int:
    """Insert a team (and optionally the captain's membership) and return ``team_id``."""
    seq = _next_id()
    tname = name or f"Team {seq}"
    ttag = tag or f"T{seq}"[:6]
    disbanded_at = datetime.now(timezone.utc) if status == "disbanded" else None
    join_ts = joined_at or datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO teams (game_id, name, tag, captain_id, status, disbanded_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING team_id
            """,
            (game_id, tname, ttag, captain_id, status, disbanded_at),
        )
        team_id = int(cur.fetchone()["team_id"])

        if add_captain_membership:
            left_at = (
                datetime(2026, 1, 2, 10, 0, tzinfo=timezone.utc)
                if status == "disbanded"
                else None
            )
            leave_reason = "team_disbanded" if status == "disbanded" else None
            cur.execute(
                """
                INSERT INTO team_memberships (team_id, user_id, joined_at, left_at, leave_reason)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (team_id, captain_id, join_ts, left_at, leave_reason),
            )
    return team_id


def add_team_member(
    conn: psycopg.Connection[Any],
    *,
    team_id: int,
    user_id: int,
    joined_at: datetime | None = None,
    left_at: datetime | None = None,
    leave_reason: str | None = None,
) -> int:
    """Insert a team membership row and return ``membership_id``."""
    join_ts = joined_at or datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc)
    if left_at is not None and leave_reason is None:
        leave_reason = "removed"
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO team_memberships (team_id, user_id, joined_at, left_at, leave_reason)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING membership_id
            """,
            (team_id, user_id, join_ts, left_at, leave_reason),
        )
        return int(cur.fetchone()["membership_id"])


def create_tournament(
    conn: psycopg.Connection[Any],
    *,
    game_id: int,
    organizer_id: int,
    name: str | None = None,
    status: str = "ongoing",
    start_date: date = date(2026, 6, 1),
    end_date: date = date(2026, 6, 2),
    max_teams: int = 8,
    prize_pool: Decimal | str | int = Decimal("1000.00"),
    record_initial_history: bool = True,
) -> int:
    """Insert a tournament (and optional initial status history row) and return ``tournament_id``."""
    seq = _next_id()
    tname = name or f"Tournament {seq}"
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO tournaments
                (game_id, organizer_id, name, status, start_date, end_date, max_teams, prize_pool)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING tournament_id
            """,
            (
                game_id,
                organizer_id,
                tname,
                status,
                start_date,
                end_date,
                max_teams,
                Decimal(str(prize_pool)),
            ),
        )
        tournament_id = int(cur.fetchone()["tournament_id"])

        if record_initial_history:
            cur.execute(
                """
                INSERT INTO tournament_status_history
                    (tournament_id, old_status, new_status, changed_by, note)
                VALUES (%s, NULL, %s, %s, %s)
                """,
                (tournament_id, status, organizer_id, "Initial test status"),
            )
    return tournament_id


def add_status_history(
    conn: psycopg.Connection[Any],
    *,
    tournament_id: int,
    old_status: str | None,
    new_status: str,
    changed_by: int,
    changed_at: datetime | None = None,
    note: str | None = None,
) -> int:
    """Append a row into ``tournament_status_history`` and return ``history_id``."""
    with conn.cursor() as cur:
        if changed_at is not None:
            cur.execute(
                """
                INSERT INTO tournament_status_history
                    (tournament_id, old_status, new_status, changed_by, changed_at, note)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING history_id
                """,
                (tournament_id, old_status, new_status, changed_by, changed_at, note),
            )
        else:
            cur.execute(
                """
                INSERT INTO tournament_status_history
                    (tournament_id, old_status, new_status, changed_by, note)
                VALUES (%s, %s, %s, %s, %s)
                RETURNING history_id
                """,
                (tournament_id, old_status, new_status, changed_by, note),
            )
        return int(cur.fetchone()["history_id"])


def create_match(
    conn: psycopg.Connection[Any],
    *,
    tournament_id: int,
    round_no: int,
    match_no: int,
    team1_id: int | None = None,
    team2_id: int | None = None,
    team1_score: int | None = None,
    team2_score: int | None = None,
    winner_team_id: int | None = None,
    status: str = "completed",
    scheduled_at: datetime | None = None,
    completed_at: datetime | None = None,
    result_entered_by: int | None = None,
    next_match_id: int | None = None,
    next_slot: int | None = None,
    best_of: int = 1,
) -> int:
    """Insert a match row and return ``match_id``."""
    if status == "completed" and completed_at is None:
        completed_at = datetime(2026, 6, 1, 18, 0, tzinfo=timezone.utc)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO matches
                (tournament_id, round_no, match_no, team1_id, team2_id,
                 team1_score, team2_score, winner_team_id, status,
                 scheduled_at, completed_at, result_entered_by,
                 next_match_id, next_slot, best_of)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING match_id
            """,
            (
                tournament_id,
                round_no,
                match_no,
                team1_id,
                team2_id,
                team1_score,
                team2_score,
                winner_team_id,
                status,
                scheduled_at,
                completed_at,
                result_entered_by,
                next_match_id,
                next_slot,
                best_of,
            ),
        )
        return int(cur.fetchone()["match_id"])


def create_four_team_completed_bracket(
    conn: psycopg.Connection[Any],
    *,
    game_id: int,
    organizer_id: int,
    team_ids: Sequence[int],
    prize_pool: Decimal | str | int = Decimal("1000.00"),
    tournament_name: str | None = None,
    match_time: datetime | None = None,
    status: str = "ongoing",
) -> int:
    """Create a 4-team single-elimination bracket with all 3 matches completed.

    Bracket outcome:
      * Semifinal 1 (Bo3): team_ids[0] beats team_ids[2] (2-0)
      * Semifinal 2 (Bo3): team_ids[1] beats team_ids[3] (2-1)
      * Final       (Bo5): team_ids[0] beats team_ids[1] (3-1)
    """
    assert len(team_ids) == 4, "Expected exactly 4 team_ids"
    t0, t1, t2, t3 = team_ids
    ts = match_time or datetime(2026, 6, 1, 18, 0, tzinfo=timezone.utc)

    tournament_id = create_tournament(
        conn,
        game_id=game_id,
        organizer_id=organizer_id,
        name=tournament_name,
        status=status,
        max_teams=4,
        prize_pool=prize_pool,
    )
    final_id = create_match(
        conn,
        tournament_id=tournament_id,
        round_no=2,
        match_no=1,
        team1_id=t0,
        team2_id=t1,
        team1_score=3,
        team2_score=1,
        winner_team_id=t0,
        status="completed",
        completed_at=ts,
        result_entered_by=organizer_id,
        best_of=5,
    )
    create_match(
        conn,
        tournament_id=tournament_id,
        round_no=1,
        match_no=1,
        team1_id=t0,
        team2_id=t2,
        team1_score=2,
        team2_score=0,
        winner_team_id=t0,
        status="completed",
        completed_at=ts,
        result_entered_by=organizer_id,
        next_match_id=final_id,
        next_slot=1,
        best_of=3,
    )
    create_match(
        conn,
        tournament_id=tournament_id,
        round_no=1,
        match_no=2,
        team1_id=t1,
        team2_id=t3,
        team1_score=2,
        team2_score=1,
        winner_team_id=t1,
        status="completed",
        completed_at=ts,
        result_entered_by=organizer_id,
        next_match_id=final_id,
        next_slot=2,
        best_of=3,
    )
    return tournament_id


def create_full_team(
    conn: psycopg.Connection[Any],
    *,
    game_id: int,
    team_size: int | None = None,
    captain_id: int | None = None,
    name: str | None = None,
    tag: str | None = None,
    status: str = "active",
) -> dict[str, Any]:
    """Create a team populated up to ``team_size`` active members (captain + teammates)."""
    if team_size is None:
        with conn.cursor() as cur:
            cur.execute("SELECT team_size FROM games WHERE game_id = %s", (game_id,))
            row = cur.fetchone()
            assert row is not None, f"Game {game_id} not found"
            team_size = int(row["team_size"])

    if captain_id is None:
        captain_id = create_user(conn)["user_id"]

    team_id = create_team(
        conn,
        game_id=game_id,
        captain_id=captain_id,
        name=name,
        tag=tag,
        status=status,
    )
    member_ids = [captain_id]
    for _ in range(max(0, team_size - 1)):
        member = create_user(conn)
        add_team_member(conn, team_id=team_id, user_id=member["user_id"])
        member_ids.append(member["user_id"])

    return {
        "team_id": team_id,
        "captain_id": captain_id,
        "member_ids": member_ids,
    }


def create_join_request(
    conn: psycopg.Connection[Any],
    *,
    team_id: int,
    user_id: int,
    message: str | None = None,
    status: str = "pending",
    decided_by: int | None = None,
    decided_at: datetime | None = None,
) -> int:
    """Insert a join_requests row and return ``request_id``."""
    if status != "pending" and decided_at is None:
        decided_at = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO join_requests
                (team_id, user_id, message, status, decided_by, decided_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING request_id
            """,
            (team_id, user_id, message, status, decided_by, decided_at),
        )
        return int(cur.fetchone()["request_id"])


def create_registration(
    conn: psycopg.Connection[Any],
    *,
    tournament_id: int,
    team_id: int,
    status: str = "pending",
    seed: int | None = None,
    decided_by: int | None = None,
    decided_at: datetime | None = None,
) -> int:
    """Insert a registrations row and return ``registration_id``."""
    if status != "pending" and decided_at is None:
        decided_at = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO registrations
                (tournament_id, team_id, status, seed, decided_by, decided_at)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING registration_id
            """,
            (tournament_id, team_id, status, seed, decided_by, decided_at),
        )
        return int(cur.fetchone()["registration_id"])


def create_result_report(
    conn: psycopg.Connection[Any],
    *,
    match_id: int,
    reported_by: int,
    reporting_team_id: int,
    team1_score: int,
    team2_score: int,
    winner_team_id: int,
    status: str = "pending",
    reviewed_by: int | None = None,
    reviewed_at: datetime | None = None,
) -> int:
    """Insert a result_reports row and return ``report_id``."""
    if status != "pending" and reviewed_at is None:
        reviewed_at = datetime.now(timezone.utc)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO result_reports
                (match_id, reported_by, reporting_team_id,
                 team1_score, team2_score, winner_team_id,
                 status, reviewed_by, reviewed_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING report_id
            """,
            (
                match_id,
                reported_by,
                reporting_team_id,
                team1_score,
                team2_score,
                winner_team_id,
                status,
                reviewed_by,
                reviewed_at,
            ),
        )
        return int(cur.fetchone()["report_id"])
