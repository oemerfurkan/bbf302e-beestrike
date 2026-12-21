"""Bracket generation and match scheduling (Flask-free domain logic).

Owner:  Muhammet Ahmet Saydam
Tables: matches, registrations, tournaments
Spec:   docs/matches.md (FR-002, FR-003, FR-005)

All functions accept a psycopg3 Connection with row_factory=dict_row and raise
DomainError subclasses; never import Flask here.
"""
from __future__ import annotations

import math
from typing import Any

import psycopg

from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    NotFoundError,
    ValidationError,
)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _advance_winner(cur, next_match_id: int, next_slot: int, winner_id: int) -> None:
    """Place winner into the correct team slot of the next match."""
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


def _build_bracket(cur, tournament_id: int, best_of: int = 1) -> int:
    """Insert single-elimination match rows. Must be called inside a transaction."""
    cur.execute(
        """
        SELECT tournament_id, status, organizer_id, start_date, end_date
        FROM tournaments
        WHERE tournament_id = %s
        """,
        (tournament_id,),
    )
    t = cur.fetchone()
    if t is None:
        raise NotFoundError(f"Tournament {tournament_id} does not exist.")
    if t["status"] != "registration_closed":
        raise BusinessRuleError(
            f"Bracket can only be generated for a tournament in "
            f"'registration_closed' status (current: '{t['status']}')."
        )

    # Cannot regenerate if any match has been played
    cur.execute(
        """
        SELECT 1 FROM matches
        WHERE tournament_id = %s
          AND status = 'completed'
        LIMIT 1
        """,
        (tournament_id,),
    )
    if cur.fetchone():
        raise BusinessRuleError(
            "Bracket cannot be regenerated after a match has been completed."
        )

    # Delete existing (pending/scheduled/bye) matches so we can regenerate
    cur.execute("DELETE FROM matches WHERE tournament_id = %s", (tournament_id,))

    # Fetch approved teams ordered by seed then registration date
    cur.execute(
        """
        SELECT team_id FROM registrations
        WHERE tournament_id = %s AND status = 'approved'
        ORDER BY seed NULLS LAST, registered_at ASC
        """,
        (tournament_id,),
    )
    team_ids = [r["team_id"] for r in cur.fetchall()]
    n = len(team_ids)
    if n < 2:
        raise BusinessRuleError(
            f"Need at least 2 approved teams to generate a bracket (found {n})."
        )

    # Pad to nearest power of 2
    rounds = math.ceil(math.log2(n))
    bracket_size = 2 ** rounds
    while len(team_ids) < bracket_size:
        team_ids.append(None)

    # Create match slots from final round down to round 1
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
            match_map[(r, m)] = cur.fetchone()["match_id"]

    # Seed teams using standard seeding (1 vs last, 2 vs second-to-last, …)
    for m in range(1, bracket_size // 2 + 1):
        team1 = team_ids[m - 1]
        team2 = team_ids[bracket_size - m]
        match_id = match_map[(1, m)]

        if team2 is None:
            # team1 gets a bye
            cur.execute(
                """
                UPDATE matches
                SET team1_id = %s, winner_team_id = %s, status = 'bye'
                WHERE match_id = %s
                """,
                (team1, team1, match_id),
            )
            cur.execute(
                "SELECT next_match_id, next_slot FROM matches WHERE match_id = %s",
                (match_id,),
            )
            nxt = cur.fetchone()
            if nxt["next_match_id"]:
                _advance_winner(cur, nxt["next_match_id"], nxt["next_slot"], team1)
        elif team1 is None:
            cur.execute(
                """
                UPDATE matches
                SET team2_id = %s, winner_team_id = %s, status = 'bye'
                WHERE match_id = %s
                """,
                (team2, team2, match_id),
            )
            cur.execute(
                "SELECT next_match_id, next_slot FROM matches WHERE match_id = %s",
                (match_id,),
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
    """Generate (or regenerate) the bracket for a registration_closed tournament."""
    if best_of not in (1, 3, 5):
        raise ValidationError("best_of must be 1, 3, or 5.")

    with conn.transaction(), conn.cursor() as cur:
        # Authorisation check
        cur.execute(
            "SELECT organizer_id FROM tournaments WHERE tournament_id = %s",
            (tournament_id,),
        )
        t = cur.fetchone()
        if t is None:
            raise NotFoundError(f"Tournament {tournament_id} does not exist.")
        if t["organizer_id"] != actor_user_id:
            raise AuthorizationError(
                "Only the assigned organizer can generate the bracket."
            )

        count = _build_bracket(cur, tournament_id, best_of=best_of)

    return {"tournament_id": tournament_id, "matches_created": count, "best_of": best_of}


def get_bracket(
    conn: psycopg.Connection[Any],
    tournament_id: int,
) -> list[dict[str, Any]]:
    """Return all match rows for the tournament bracket view."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM tournaments WHERE tournament_id = %s", (tournament_id,)
        )
        if cur.fetchone() is None:
            raise NotFoundError(f"Tournament {tournament_id} does not exist.")

        cur.execute(
            """
            SELECT
                m.match_id,
                m.round_no,
                m.match_no,
                m.best_of,
                m.team1_id,
                t1.name   AS team1_name,
                m.team2_id,
                t2.name   AS team2_name,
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
            WHERE m.tournament_id = %s
            ORDER BY m.round_no ASC, m.match_no ASC
            """,
            (tournament_id,),
        )
        return cur.fetchall()


def get_upcoming_matches(
    conn: psycopg.Connection[Any],
    tournament_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return upcoming (pending/scheduled) non-bye matches, optionally filtered."""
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
                t1.name   AS team1_name,
                t2.name   AS team2_name,
                m.status,
                m.scheduled_at
            FROM matches m
            JOIN tournaments tour ON tour.tournament_id = m.tournament_id
            LEFT JOIN teams t1 ON t1.team_id = m.team1_id
            LEFT JOIN teams t2 ON t2.team_id = m.team2_id
            WHERE m.status IN ('pending', 'scheduled')
              AND (%s::integer IS NULL OR m.tournament_id = %s::integer)
            ORDER BY m.scheduled_at NULLS LAST, m.tournament_id, m.round_no, m.match_no
            """,
            (tournament_id, tournament_id),
        )
        return cur.fetchall()


def get_team_path(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    team_id: int,
) -> list[dict[str, Any]]:
    """Return a team's bracket path (recursive CTE). Raises NotFoundError if no matches."""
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
        rows = cur.fetchall()

    if not rows:
        raise NotFoundError(
            f"Team {team_id} has no matches in tournament {tournament_id}."
        )
    return rows


def schedule_match(
    conn: psycopg.Connection[Any],
    match_id: int,
    actor_user_id: int,
    scheduled_at: str,
) -> dict[str, Any]:
    """Set the scheduled_at for a match (organizer* only)."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT m.match_id, m.tournament_id, m.status,
                   t.organizer_id, t.status AS tournament_status,
                   t.start_date, t.end_date
            FROM matches m
            JOIN tournaments t ON t.tournament_id = m.tournament_id
            WHERE m.match_id = %s
            """,
            (match_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise NotFoundError(f"Match {match_id} does not exist.")
        if row["organizer_id"] != actor_user_id:
            raise AuthorizationError("Only the assigned organizer can schedule matches.")
        if row["tournament_status"] not in ("registration_closed", "ongoing"):
            raise BusinessRuleError(
                f"Matches can only be scheduled when the tournament is "
                f"'registration_closed' or 'ongoing' (current: '{row['tournament_status']}')."
            )
        if row["status"] in ("completed", "bye"):
            raise BusinessRuleError(
                f"Cannot schedule a match with status '{row['status']}'."
            )
        if not scheduled_at:
            raise ValidationError("scheduled_at is required.")

        # Validate scheduled_at falls within tournament date range (FR-003)
        cur.execute(
            """
            SELECT
                %s::timestamptz::date < %s::date AS before_start,
                %s::timestamptz::date > %s::date AS after_end
            """,
            (scheduled_at, row["start_date"], scheduled_at, row["end_date"]),
        )
        date_check = cur.fetchone()
        if date_check["before_start"]:
            raise ValidationError(
                "scheduled_at cannot be before the tournament start date."
            )
        if date_check["after_end"]:
            raise ValidationError(
                "scheduled_at cannot be after the tournament end date."
            )

        cur.execute(
            """
            UPDATE matches
            SET scheduled_at = %s::timestamptz,
                status = CASE WHEN status = 'pending' THEN 'scheduled' ELSE status END
            WHERE match_id = %s
            RETURNING match_id, tournament_id, round_no, match_no, status, scheduled_at
            """,
            (scheduled_at, match_id),
        )
        return cur.fetchone()


def set_round_format(
    conn: psycopg.Connection[Any],
    match_id: int,
    actor_user_id: int,
    best_of: int,
) -> dict[str, Any]:
    """Update best_of for all non-bye matches in a round atomically.

    Rejects if any match in the round is completed OR has a pending report.
    """
    if best_of not in (1, 3, 5):
        raise ValidationError("best_of must be 1, 3, or 5.")

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT m.match_id, m.tournament_id, m.round_no, m.status,
                   t.organizer_id, t.status AS tournament_status
            FROM matches m
            JOIN tournaments t ON t.tournament_id = m.tournament_id
            WHERE m.match_id = %s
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

        t_id = row["tournament_id"]
        round_no = row["round_no"]

        # Reject if any match in round is completed
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM matches
            WHERE tournament_id = %s AND round_no = %s AND status = 'completed'
            """,
            (t_id, round_no),
        )
        if cur.fetchone()["n"] > 0:
            raise BusinessRuleError(
                "Cannot change format: at least one match in this round is already completed."
            )

        # Reject if any match in round has already started (scheduled_at <= now)
        if row["tournament_status"] == "ongoing":
            cur.execute(
                """
                SELECT COUNT(*) AS n FROM matches
                WHERE tournament_id = %s AND round_no = %s
                  AND status = 'scheduled' AND scheduled_at <= now()
                """,
                (t_id, round_no),
            )
            if cur.fetchone()["n"] > 0:
                raise BusinessRuleError(
                    "Cannot change format: at least one match in this round has already started."
                )

        # Reject if any match in round has a pending report (BS-011)
        cur.execute(
            """
            SELECT COUNT(*) AS n
            FROM result_reports rr
            JOIN matches m ON m.match_id = rr.match_id
            WHERE m.tournament_id = %s AND m.round_no = %s AND rr.status = 'pending'
            """,
            (t_id, round_no),
        )
        if cur.fetchone()["n"] > 0:
            raise BusinessRuleError(
                "Cannot change format: at least one match in this round has a pending report."
            )

        # Update all non-bye matches in the round
        cur.execute(
            """
            UPDATE matches SET best_of = %s
            WHERE tournament_id = %s AND round_no = %s AND status <> 'bye'
            """,
            (best_of, t_id, round_no),
        )

    return {"tournament_id": t_id, "round_no": round_no, "best_of": best_of}
