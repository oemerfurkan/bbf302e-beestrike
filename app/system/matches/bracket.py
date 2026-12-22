"""Bracket generation, round format management, and match scheduling (Flask-free).

Owner:  Muhammet Ahmet Saydam
Tables: matches (tournament & registration reads delegated to app.system.tournaments)
Spec:   docs/matches.md (BS-001..BS-007, BS-010, BS-011, FR-001..FR-003, FR-005, FR-010)

All functions accept a psycopg3 Connection with row_factory=dict_row and raise
DomainError subclasses; never import Flask here.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

import psycopg

from app.system import tournaments as tournaments_system
from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    NotFoundError,
    ValidationError,
)
from app.system.core.guards import ensure_team_exists, ensure_tournament_exists

from .types import BracketMatchRow, TeamPathRow, UpcomingMatchRow

_VALID_BEST_OF = (1, 3, 5)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _validate_best_of(best_of: Any) -> int:
    if (
        isinstance(best_of, bool)
        or not isinstance(best_of, int)
        or best_of not in _VALID_BEST_OF
    ):
        raise ValidationError("best_of must be 1, 3, or 5.")
    return best_of


def _parse_iso_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("scheduled_at must be a valid ISO-8601 timestamp.")
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError(
            "scheduled_at must be a valid ISO-8601 timestamp (e.g. '2026-06-01T18:00:00Z')."
        ) from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _advance_winner(
    cur: psycopg.Cursor[Any], next_match_id: int, next_slot: int, winner_id: int
) -> None:
    """Place winner into the correct team slot of the next match (FR-005)."""
    if next_slot == 1:
        cur.execute(
            "UPDATE matches SET team1_id = %s WHERE match_id = %s",
            (winner_id, next_match_id),
        )
    else:
        cur.execute(
            "UPDATE matches SET team2_id = %s WHERE match_id = %s",
            (winner_id, next_match_id),
        )


def verify_bracket_ready_for_start(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    approved_registrations: Sequence[dict[str, Any]],
) -> None:
    """Verify that the generated bracket exists and matches current approved teams & seeds.

    Called atomically by ``tournaments.start_tournament`` (FR-004 / FR-009 / FR-012).
    """
    n = len(approved_registrations)
    if n < 2:
        raise BusinessRuleError(
            f"Tournament needs at least 2 approved teams to start (currently approved: {n})."
        )

    rounds = math.ceil(math.log2(n))
    bracket_size = 2**rounds
    expected_total_matches = bracket_size - 1
    expected_r1_matches = bracket_size // 2

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT match_id, round_no, match_no, team1_id, team2_id, status
            FROM matches
            WHERE tournament_id = %s
            ORDER BY round_no ASC, match_no ASC
            """,
            (tournament_id,),
        )
        all_matches = cur.fetchall()

    if not all_matches:
        raise BusinessRuleError(
            "Tournament bracket has not been generated yet. "
            "Generate the bracket before starting the tournament."
        )

    r1_matches = [m for m in all_matches if m["round_no"] == 1]
    if (
        len(all_matches) != expected_total_matches
        or len(r1_matches) != expected_r1_matches
    ):
        raise BusinessRuleError(
            "Tournament bracket is out of date with the current approved teams. "
            "Regenerate the bracket before starting the tournament."
        )

    # Reconstruct the seeded slot order [0 .. bracket_size - 1] from Round 1 matches
    reconstructed: list[int | None] = [None] * bracket_size
    for idx, match in enumerate(r1_matches, start=1):
        if match["match_no"] != idx:
            raise BusinessRuleError(
                "Tournament bracket structure is invalid. Regenerate the bracket before starting."
            )
        reconstructed[idx - 1] = match["team1_id"]
        reconstructed[bracket_size - idx] = match["team2_id"]

    seeded_ids = [
        int(r["team_id"]) for r in approved_registrations if r["seed"] is not None
    ]
    unseeded_ids = [
        int(r["team_id"]) for r in approved_registrations if r["seed"] is None
    ]

    actual_seeded_prefix = reconstructed[: len(seeded_ids)]
    actual_unseeded_slice = reconstructed[len(seeded_ids) : n]
    actual_bye_tail = reconstructed[n:]

    if (
        actual_seeded_prefix != seeded_ids
        or any(tid is None for tid in actual_unseeded_slice)
        or set(actual_unseeded_slice) != set(unseeded_ids)
        or any(tid is not None for tid in actual_bye_tail)
    ):
        raise BusinessRuleError(
            "Tournament bracket does not reflect the current approved teams or seed assignments. "
            "Regenerate the bracket before starting the tournament."
        )


def _build_bracket(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    best_of: int = 1,
) -> int:
    """Insert single-elimination match rows. Must be called inside a transaction with tournament locked."""
    approved = tournaments_system.get_approved_registrations(conn, tournament_id)
    n = len(approved)
    if n < 2:
        raise BusinessRuleError(
            f"Need at least 2 approved teams to generate a bracket (found {n})."
        )

    # FR-002: seeded teams first in ascending seed order, unseeded teams in random order
    seeded_ids = [int(r["team_id"]) for r in approved if r["seed"] is not None]
    unseeded_ids = [int(r["team_id"]) for r in approved if r["seed"] is None]
    random.shuffle(unseeded_ids)
    team_ids: list[int | None] = seeded_ids + unseeded_ids

    rounds = math.ceil(math.log2(n))
    bracket_size = 2**rounds
    while len(team_ids) < bracket_size:
        team_ids.append(None)

    with conn.cursor() as cur:
        # Defensive guard against deleting completed matches
        cur.execute(
            """
            SELECT 1 FROM matches
            WHERE tournament_id = %s AND status = 'completed'
            LIMIT 1
            """,
            (tournament_id,),
        )
        if cur.fetchone():
            raise BusinessRuleError(
                "Bracket cannot be regenerated after a match has been completed."
            )

        # Delete existing matches (and cascading reports) to regenerate cleanly (BS-006)
        cur.execute("DELETE FROM matches WHERE tournament_id = %s", (tournament_id,))

        # Create match slots from final round down to round 1 (BS-001)
        match_map: dict[tuple[int, int], int] = {}
        for r in range(rounds, 0, -1):
            n_matches = 2 ** (rounds - r)
            for m in range(1, n_matches + 1):
                if r < rounds:
                    next_match_no = math.ceil(m / 2)
                    next_slot = 1 if m % 2 == 1 else 2
                    next_match_id = match_map[(r + 1, next_match_no)]
                else:
                    next_match_id = None
                    next_slot = None

                cur.execute(
                    """
                    INSERT INTO matches
                        (tournament_id, round_no, match_no, status,
                         next_match_id, next_slot, best_of)
                    VALUES (%s, %s, %s, 'pending', %s, %s, %s)
                    RETURNING match_id
                    """,
                    (tournament_id, r, m, next_match_id, next_slot, best_of),
                )
                match_map[(r, m)] = int(cur.fetchone()["match_id"])

        # Seed round-1 matchups (1 vs last, 2 vs second-to-last, ...) and auto-advance byes (FR-005)
        for m in range(1, bracket_size // 2 + 1):
            team1 = team_ids[m - 1]
            team2 = team_ids[bracket_size - m]
            match_id = match_map[(1, m)]

            if team2 is None:
                cur.execute(
                    """
                    UPDATE matches
                    SET team1_id = %s, winner_team_id = %s, status = 'bye'
                    WHERE match_id = %s
                    RETURNING next_match_id, next_slot
                    """,
                    (team1, team1, match_id),
                )
                nxt = cur.fetchone()
                if nxt["next_match_id"] and team1 is not None:
                    _advance_winner(cur, nxt["next_match_id"], nxt["next_slot"], team1)
            elif team1 is None:
                cur.execute(
                    """
                    UPDATE matches
                    SET team2_id = %s, winner_team_id = %s, status = 'bye'
                    WHERE match_id = %s
                    RETURNING next_match_id, next_slot
                    """,
                    (team2, team2, match_id),
                )
                nxt = cur.fetchone()
                if nxt["next_match_id"]:
                    _advance_winner(cur, nxt["next_match_id"], nxt["next_slot"], team2)
            else:
                cur.execute(
                    "UPDATE matches SET team1_id = %s, team2_id = %s WHERE match_id = %s",
                    (team1, team2, match_id),
                )

    return len(match_map)


# ---------------------------------------------------------------------------
# Public functions
# ---------------------------------------------------------------------------


def generate_bracket(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
    best_of: int = 1,
) -> dict[str, Any]:
    """Generate (or regenerate) the bracket for a registration_closed tournament (FR-002)."""
    validated_bo = _validate_best_of(best_of)

    with conn.transaction():
        t = tournaments_system.get_tournament_for_update(conn, tournament_id)
        if t["organizer_id"] != actor_user_id:
            raise AuthorizationError(
                "Only the assigned organizer can generate the bracket."
            )
        if t["status"] != "registration_closed":
            raise BusinessRuleError(
                f"Bracket can only be generated for a tournament in "
                f"'registration_closed' status (current: '{t['status']}')."
            )

        count = _build_bracket(conn, tournament_id, best_of=validated_bo)

    return {
        "tournament_id": tournament_id,
        "matches_created": count,
        "best_of": validated_bo,
    }


def get_bracket(
    conn: psycopg.Connection[Any],
    tournament_id: int,
) -> list[BracketMatchRow]:
    """Return all match rows (with seed info and best_of) for the bracket view (FR-001)."""
    ensure_tournament_exists(conn, tournament_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                m.match_id,
                m.round_no,
                m.match_no,
                m.best_of,
                m.team1_id,
                t1.name   AS team1_name,
                r1.seed   AS team1_seed,
                m.team2_id,
                t2.name   AS team2_name,
                r2.seed   AS team2_seed,
                m.team1_score,
                m.team2_score,
                m.winner_team_id,
                tw.name   AS winner_name,
                m.status,
                m.scheduled_at,
                m.completed_at,
                m.next_match_id,
                m.next_slot
            FROM matches m
            LEFT JOIN teams t1 ON t1.team_id = m.team1_id
            LEFT JOIN teams t2 ON t2.team_id = m.team2_id
            LEFT JOIN teams tw ON tw.team_id = m.winner_team_id
            LEFT JOIN registrations r1
                ON r1.tournament_id = m.tournament_id AND r1.team_id = m.team1_id
            LEFT JOIN registrations r2
                ON r2.tournament_id = m.tournament_id AND r2.team_id = m.team2_id
            WHERE m.tournament_id = %s
            ORDER BY m.round_no ASC, m.match_no ASC
            """,
            (tournament_id,),
        )
        return list(cur.fetchall())


def get_upcoming_matches(
    conn: psycopg.Connection[Any],
    tournament_id: int | None = None,
) -> list[UpcomingMatchRow]:
    """Return upcoming (pending/scheduled) non-bye matches in active tournaments (FR-001)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                m.match_id,
                m.tournament_id,
                tour.name AS tournament_name,
                m.round_no,
                m.match_no,
                m.best_of,
                m.team1_id,
                t1.name   AS team1_name,
                m.team2_id,
                t2.name   AS team2_name,
                m.status,
                m.scheduled_at
            FROM matches m
            JOIN tournaments tour ON tour.tournament_id = m.tournament_id
            LEFT JOIN teams t1 ON t1.team_id = m.team1_id
            LEFT JOIN teams t2 ON t2.team_id = m.team2_id
            WHERE m.status IN ('pending', 'scheduled')
              AND tour.status IN ('registration_closed', 'ongoing')
              AND (%s::integer IS NULL OR m.tournament_id = %s::integer)
            ORDER BY m.scheduled_at NULLS LAST, m.tournament_id, m.round_no, m.match_no
            """,
            (tournament_id, tournament_id),
        )
        return list(cur.fetchall())


def get_team_path(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    team_id: int,
) -> list[TeamPathRow]:
    """Return a team's bracket path via recursive CTE (FR-001). Raises NotFoundError if none."""
    ensure_tournament_exists(conn, tournament_id)
    ensure_team_exists(conn, team_id)

    with conn.cursor() as cur:
        cur.execute(
            """
            WITH RECURSIVE path AS (
                SELECT m.match_id, m.round_no, m.match_no,
                       m.team1_id, m.team2_id, m.winner_team_id,
                       m.team1_score, m.team2_score,
                       m.next_match_id, m.next_slot, m.status, m.best_of
                FROM matches m
                WHERE m.tournament_id = %s
                  AND %s IN (m.team1_id, m.team2_id)
                  AND m.round_no = 1

                UNION ALL

                SELECT m.match_id, m.round_no, m.match_no,
                       m.team1_id, m.team2_id, m.winner_team_id,
                       m.team1_score, m.team2_score,
                       m.next_match_id, m.next_slot, m.status, m.best_of
                FROM matches m
                JOIN path p ON m.match_id = p.next_match_id
                WHERE p.winner_team_id = %s
            )
            SELECT
                p.match_id,
                p.round_no,
                p.match_no,
                p.best_of,
                t1.name  AS team1_name,
                t2.name  AS team2_name,
                tw.name  AS winner_name,
                p.status,
                p.team1_score,
                p.team2_score
            FROM path p
            LEFT JOIN teams t1 ON t1.team_id = p.team1_id
            LEFT JOIN teams t2 ON t2.team_id = p.team2_id
            LEFT JOIN teams tw ON tw.team_id = p.winner_team_id
            ORDER BY p.round_no ASC
            """,
            (tournament_id, team_id, team_id),
        )
        rows = list(cur.fetchall())

    if not rows:
        raise NotFoundError(
            f"Team {team_id} has no matches in tournament {tournament_id}."
        )
    return rows


def schedule_match(
    conn: psycopg.Connection[Any],
    match_id: int,
    actor_user_id: int,
    scheduled_at: str | datetime,
) -> dict[str, Any]:
    """Set or update the scheduled_at timestamp for a match (FR-003, organizer* only)."""
    parsed_dt = _parse_iso_datetime(scheduled_at)

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT m.match_id, m.tournament_id, m.status,
                   t.organizer_id, t.status AS tournament_status,
                   t.start_date, t.end_date
            FROM matches m
            JOIN tournaments t ON t.tournament_id = m.tournament_id
            WHERE m.match_id = %s
            FOR UPDATE OF m, t
            """,
            (match_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise NotFoundError(f"Match {match_id} does not exist.")
        if row["organizer_id"] != actor_user_id:
            raise AuthorizationError(
                "Only the assigned organizer can schedule matches."
            )
        if row["tournament_status"] not in ("registration_closed", "ongoing"):
            raise BusinessRuleError(
                f"Matches can only be scheduled when the tournament is "
                f"'registration_closed' or 'ongoing' (current: '{row['tournament_status']}')."
            )
        if row["status"] in ("completed", "bye"):
            raise BusinessRuleError(
                f"Cannot schedule a match with status '{row['status']}'."
            )

        sched_date = parsed_dt.astimezone(timezone.utc).date()
        if sched_date < row["start_date"]:
            raise ValidationError(
                "scheduled_at cannot be before the tournament start date."
            )
        if sched_date > row["end_date"]:
            raise ValidationError(
                "scheduled_at cannot be after the tournament end date."
            )

        cur.execute(
            """
            UPDATE matches
            SET scheduled_at = %s,
                status = CASE WHEN status = 'pending' THEN 'scheduled' ELSE status END
            WHERE match_id = %s
            RETURNING match_id, tournament_id, round_no, match_no, status, scheduled_at
            """,
            (parsed_dt, match_id),
        )
        return cur.fetchone()


def set_round_format(
    conn: psycopg.Connection[Any],
    match_id: int,
    actor_user_id: int,
    best_of: int,
) -> dict[str, Any]:
    """Update best_of for all non-bye matches in a round atomically (FR-010, BS-010, BS-011).

    Locks the tournament and all matches in the round, rejecting if any match
    in the round is completed, has started (in an ongoing tournament), or has a
    pending captain report.
    """
    validated_bo = _validate_best_of(best_of)

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT m.match_id, m.tournament_id, m.round_no, m.status,
                   t.organizer_id, t.status AS tournament_status
            FROM matches m
            JOIN tournaments t ON t.tournament_id = m.tournament_id
            WHERE m.match_id = %s
            FOR UPDATE OF m, t
            """,
            (match_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise NotFoundError(f"Match {match_id} does not exist.")
        if row["organizer_id"] != actor_user_id:
            raise AuthorizationError(
                "Only the assigned organizer can change the match format."
            )
        if row["tournament_status"] not in ("registration_closed", "ongoing"):
            raise BusinessRuleError(
                f"Round format can only be changed when the tournament is "
                f"'registration_closed' or 'ongoing' (current: '{row['tournament_status']}')."
            )
        if row["status"] == "bye":
            raise BusinessRuleError("Cannot change format of a bye match.")

        t_id = int(row["tournament_id"])
        round_no = int(row["round_no"])

        # Lock all matches in the target round to prevent concurrent result/report races (BS-010)
        cur.execute(
            """
            SELECT match_id, status,
                   (scheduled_at IS NOT NULL AND scheduled_at <= now()) AS has_started_time
            FROM matches
            WHERE tournament_id = %s AND round_no = %s
            ORDER BY match_id ASC
            FOR UPDATE
            """,
            (t_id, round_no),
        )
        round_matches = cur.fetchall()

        if any(rm["status"] == "completed" for rm in round_matches):
            raise BusinessRuleError(
                "Cannot change format: at least one match in this round is already completed."
            )

        if row["tournament_status"] == "ongoing" and any(
            rm["status"] != "bye" and rm["has_started_time"] for rm in round_matches
        ):
            raise BusinessRuleError(
                "Cannot change format: at least one match in this round has already started."
            )

        cur.execute(
            """
            SELECT COUNT(*) AS n
            FROM result_reports rr
            JOIN matches m ON m.match_id = rr.match_id
            WHERE m.tournament_id = %s AND m.round_no = %s AND rr.status = 'pending'
            """,
            (t_id, round_no),
        )
        if int(cur.fetchone()["n"]) > 0:
            raise BusinessRuleError(
                "Cannot change format: at least one match in this round has a pending report."
            )

        cur.execute(
            """
            UPDATE matches SET best_of = %s
            WHERE tournament_id = %s AND round_no = %s AND status <> 'bye'
            """,
            (validated_bo, t_id, round_no),
        )

    return {"tournament_id": t_id, "round_no": round_no, "best_of": validated_bo}
