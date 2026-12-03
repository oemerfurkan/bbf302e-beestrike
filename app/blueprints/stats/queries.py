"""Raw SQL queries for statistics, rankings, placements, and status history.

Owner:  Emre Erbekin
Tables: placements, tournament_status_history
Requirements: FR-29 to FR-35, NFR-13 to NFR-15

All queries are raw, parameterized SQL through psycopg 3 (no ORM).
Functions accept an optional ``conn`` argument so they can be called either
inside a Flask request (defaulting to ``app.db.get_db()``) or from a
standalone script / test.
"""
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, TypedDict

import psycopg

from app.db import get_db

_CENT = Decimal("0.01")


class RecordedPlacement(TypedDict):
    team_id: int
    place_from: int
    place_to: int
    eliminated_round: int | None
    prize_amount: Decimal


class TournamentPlacementRow(TypedDict):
    tournament_id: int
    team_id: int
    team_name: str
    team_tag: str
    place_from: int
    place_to: int
    eliminated_round: int | None
    prize_amount: Decimal
    recorded_at: datetime


class TournamentStatusHistoryRow(TypedDict):
    history_id: int
    tournament_id: int
    old_status: str | None
    new_status: str
    changed_by: int
    changed_by_username: str
    changed_at: datetime
    note: str | None


class PlayerStatsRow(TypedDict):
    user_id: int
    username: str
    gamertag: str | None
    country_code: str | None
    matches_played: int
    wins: int
    losses: int
    win_rate: Decimal
    tournaments_played: int
    best_place: int | None
    championships: int


class PlayerTournamentHistoryRow(TypedDict):
    tournament_id: int
    tournament_name: str
    tournament_status: str
    start_date: date
    end_date: date
    game_id: int
    game_name: str
    team_id: int
    team_name: str
    team_tag: str
    matches_played: int
    wins: int
    losses: int
    place_from: int | None
    place_to: int | None
    eliminated_round: int | None
    prize_amount: Decimal | None


def _resolve_conn(conn):
    return conn if conn is not None else get_db()


def _calculate_placements(matches, prize_pool):
    """Compute final placements and prize amounts from a tournament's matches.

    ``matches`` must contain all non-bye matches of a completed single-elimination
    tournament, each with keys: ``round_no``, ``team1_id``, ``team2_id``,
    ``winner_team_id``, ``next_match_id``.
    """
    final_matches = [m for m in matches if m["next_match_id"] is None]
    if len(final_matches) != 1:
        raise ValueError("Tournament must have exactly one final match.")

    final_match = final_matches[0]
    champion_id = final_match["winner_team_id"]
    if champion_id is None:
        raise ValueError("Final match does not have an official winner yet.")

    # Group eliminated teams (losers) by round_no, from final down to round 1.
    losers_by_round = {}
    for m in matches:
        if m["winner_team_id"] is None:
            raise ValueError("All non-bye matches must be completed before finishing.")
        loser_id = (
            m["team2_id"] if m["winner_team_id"] == m["team1_id"] else m["team1_id"]
        )
        if loser_id is not None:
            losers_by_round.setdefault(m["round_no"], []).append(loser_id)

    total_teams = 1 + sum(len(ids) for ids in losers_by_round.values())
    pool = Decimal(prize_pool)

    # FR-29 prize split:
    # - 2-team tournament (no 3rd place): 70% / 30%
    # - 3+ teams: 50% / 30% / 20% (3rd-place pool split equally among shared 3rd)
    if total_teams == 2:
        first_prize = (pool * Decimal("0.70")).quantize(_CENT, rounding=ROUND_HALF_UP)
        second_prize = pool - first_prize
        third_pool = Decimal("0.00")
    else:
        first_prize = (pool * Decimal("0.50")).quantize(_CENT, rounding=ROUND_HALF_UP)
        second_prize = (pool * Decimal("0.30")).quantize(_CENT, rounding=ROUND_HALF_UP)
        third_pool = pool - first_prize - second_prize

    rows = [
        {
            "team_id": champion_id,
            "place_from": 1,
            "place_to": 1,
            "eliminated_round": None,
            "prize_amount": first_prize,
        }
    ]

    next_place = 2
    for round_no in sorted(losers_by_round.keys(), reverse=True):
        losers = losers_by_round[round_no]
        place_from = next_place
        place_to = next_place + len(losers) - 1

        if place_from == 2:
            prize = second_prize
        elif place_from == 3:
            prize = (third_pool / Decimal(len(losers))).quantize(
                _CENT, rounding=ROUND_HALF_UP
            )
        else:
            prize = Decimal("0.00")

        for team_id in losers:
            rows.append(
                {
                    "team_id": team_id,
                    "place_from": place_from,
                    "place_to": place_to,
                    "eliminated_round": round_no,
                    "prize_amount": prize,
                }
            )

        next_place += len(losers)

    return rows


# ---------------------------------------------------------------------------
# FR-29: Finish a tournament, record placements, and log status history (C, R, U)
# ---------------------------------------------------------------------------


def finish_tournament_and_record_placements(
    tournament_id: int,
    changed_by: int,
    note: str | None = None,
    conn: psycopg.Connection[Any] | None = None,
) -> list[RecordedPlacement]:
    """Mark an ongoing tournament as finished and record all placements & prizes.

    Runs atomically in a single transaction:
      1. Locks the tournament row (SELECT ... FOR UPDATE) and verifies status.
      2. Verifies all non-bye matches are completed and computes placements.
      3. UPDATEs tournaments.status to 'finished'.
      4. INSERTs the status transition into tournament_status_history.
      5. INSERTs one row per team into placements.

    Returns the list of inserted placement dicts.
    """
    db_conn = _resolve_conn(conn)

    with db_conn.transaction(), db_conn.cursor() as cur:
        # 1. Lock the tournament row to prevent concurrent status changes.
        cur.execute(
            """
                SELECT tournament_id, status, prize_pool
                FROM tournaments
                WHERE tournament_id = %s
                FOR UPDATE
                """,
            (tournament_id,),
        )
        tournament = cur.fetchone()
        if tournament is None:
            raise ValueError(f"Tournament {tournament_id} does not exist.")
        if tournament["status"] != "ongoing":
            raise ValueError(
                f"Tournament {tournament_id} cannot be finished from status "
                f"'{tournament['status']}' (must be 'ongoing')."
            )

        # 2. Fetch all non-bye matches of the tournament.
        cur.execute(
            """
                SELECT match_id, round_no, match_no, team1_id, team2_id,
                       winner_team_id, status, next_match_id
                FROM matches
                WHERE tournament_id = %s
                  AND status <> 'bye'
                ORDER BY round_no DESC, match_no ASC
                """,
            (tournament_id,),
        )
        matches = cur.fetchall()
        if not matches:
            raise ValueError(
                f"Tournament {tournament_id} has no played matches."
            )

        incomplete = [m["match_id"] for m in matches if m["status"] != "completed"]
        if incomplete:
            raise ValueError(
                f"Tournament {tournament_id} still has incomplete matches: {incomplete}"
            )

        placement_rows = _calculate_placements(matches, tournament["prize_pool"])

        # 3. Transition tournament status to 'finished'.
        cur.execute(
            """
                UPDATE tournaments
                SET status = 'finished'
                WHERE tournament_id = %s
                """,
            (tournament_id,),
        )

        # 4. Append the status change to tournament_status_history.
        cur.execute(
            """
                INSERT INTO tournament_status_history
                    (tournament_id, old_status, new_status, changed_by, note)
                VALUES (%s, %s, 'finished', %s, %s)
                """,
            (tournament_id, tournament["status"], changed_by, note),
        )

        # 5. Insert frozen final placements and prizes.
        cur.executemany(
            """
                INSERT INTO placements
                    (tournament_id, team_id, place_from, place_to,
                     eliminated_round, prize_amount)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
            [
                (
                    tournament_id,
                    row["team_id"],
                    row["place_from"],
                    row["place_to"],
                    row["eliminated_round"],
                    row["prize_amount"],
                )
                for row in placement_rows
            ],
        )

    return placement_rows


def get_tournament_placements(
    tournament_id: int,
    conn: psycopg.Connection[Any] | None = None,
) -> list[TournamentPlacementRow]:
    """Return recorded final placements and prizes for a tournament (FR-29)."""
    db_conn = _resolve_conn(conn)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT p.tournament_id,
                   p.team_id,
                   t.name AS team_name,
                   t.tag AS team_tag,
                   p.place_from,
                   p.place_to,
                   p.eliminated_round,
                   p.prize_amount,
                   p.recorded_at
            FROM placements p
            JOIN teams t ON t.team_id = p.team_id
            WHERE p.tournament_id = %s
            ORDER BY p.place_from ASC, t.name ASC
            """,
            (tournament_id,),
        )
        return cur.fetchall()


def get_tournament_status_history(
    tournament_id: int,
    conn: psycopg.Connection[Any] | None = None,
) -> list[TournamentStatusHistoryRow]:
    """Return the chronological status timeline of a tournament (FR-30)."""
    db_conn = _resolve_conn(conn)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            SELECT h.history_id,
                   h.tournament_id,
                   h.old_status,
                   h.new_status,
                   h.changed_by,
                   u.username AS changed_by_username,
                   h.changed_at,
                   h.note
            FROM tournament_status_history h
            JOIN users u ON u.user_id = h.changed_by
            WHERE h.tournament_id = %s
            ORDER BY h.changed_at ASC, h.history_id ASC
            """,
            (tournament_id,),
        )
        return cur.fetchall()


# ---------------------------------------------------------------------------
# FR-33 (Q-11): Player statistics and tournament history (R)
# ---------------------------------------------------------------------------


def get_player_stats(
    user_id: int,
    conn: psycopg.Connection[Any] | None = None,
) -> PlayerStatsRow | None:
    """Return aggregate career statistics for a player (FR-33 / Q-11).

    Only completed non-bye matches where the player was on the team's roster
    at the match timestamp (between ``joined_at`` and ``left_at``) are counted.
    Returns ``None`` if the user does not exist.
    """
    db_conn = _resolve_conn(conn)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            WITH player_matches AS (
                SELECT DISTINCT
                       m.match_id,
                       m.tournament_id,
                       tm.team_id,
                       (m.winner_team_id = tm.team_id) AS is_win
                FROM team_memberships tm
                JOIN matches m
                  ON tm.team_id IN (m.team1_id, m.team2_id)
                 AND m.status = 'completed'
                 AND COALESCE(m.completed_at, m.scheduled_at) >= tm.joined_at
                 AND (
                     tm.left_at IS NULL
                     OR COALESCE(m.completed_at, m.scheduled_at) <= tm.left_at
                 )
                WHERE tm.user_id = %s
            ),
            player_tournaments AS (
                SELECT DISTINCT tournament_id, team_id
                FROM player_matches
            ),
            placement_summary AS (
                SELECT MIN(p.place_from) AS best_place,
                       COUNT(*) FILTER (WHERE p.place_from = 1) AS championships
                FROM player_tournaments pt
                JOIN placements p
                  ON p.tournament_id = pt.tournament_id
                 AND p.team_id = pt.team_id
            )
            SELECT u.user_id,
                   u.username,
                   pp.gamertag,
                   pp.country_code,
                   COUNT(pm.match_id) AS matches_played,
                   COUNT(pm.match_id) FILTER (WHERE pm.is_win) AS wins,
                   COUNT(pm.match_id) FILTER (WHERE NOT pm.is_win) AS losses,
                   CASE
                       WHEN COUNT(pm.match_id) = 0 THEN 0.00
                       ELSE ROUND(
                           100.0 * COUNT(pm.match_id) FILTER (WHERE pm.is_win)
                           / COUNT(pm.match_id),
                           2
                       )
                   END AS win_rate,
                   COUNT(DISTINCT pm.tournament_id) AS tournaments_played,
                   ps.best_place,
                   COALESCE(ps.championships, 0) AS championships
            FROM users u
            LEFT JOIN player_profiles pp ON pp.user_id = u.user_id
            LEFT JOIN player_matches pm ON TRUE
            CROSS JOIN placement_summary ps
            WHERE u.user_id = %s
            GROUP BY u.user_id, u.username, pp.gamertag, pp.country_code,
                     ps.best_place, ps.championships
            """,
            (user_id, user_id),
        )
        return cur.fetchone()


def get_player_tournament_history(
    user_id: int,
    conn: psycopg.Connection[Any] | None = None,
) -> list[PlayerTournamentHistoryRow]:
    """Return a player's tournament history with match counts and final placements (FR-33 / Q-11).

    Each row represents a tournament in which the player participated in at
    least one completed non-bye match while on the team's roster.
    """
    db_conn = _resolve_conn(conn)
    with db_conn.cursor() as cur:
        cur.execute(
            """
            WITH player_matches AS (
                SELECT DISTINCT
                       m.match_id,
                       m.tournament_id,
                       tm.team_id,
                       (m.winner_team_id = tm.team_id) AS is_win
                FROM team_memberships tm
                JOIN matches m
                  ON tm.team_id IN (m.team1_id, m.team2_id)
                 AND m.status = 'completed'
                 AND COALESCE(m.completed_at, m.scheduled_at) >= tm.joined_at
                 AND (
                     tm.left_at IS NULL
                     OR COALESCE(m.completed_at, m.scheduled_at) <= tm.left_at
                 )
                WHERE tm.user_id = %s
            )
            SELECT tr.tournament_id,
                   tr.name AS tournament_name,
                   tr.status AS tournament_status,
                   tr.start_date,
                   tr.end_date,
                   g.game_id,
                   g.name AS game_name,
                   t.team_id,
                   t.name AS team_name,
                   t.tag AS team_tag,
                   COUNT(pm.match_id) AS matches_played,
                   COUNT(pm.match_id) FILTER (WHERE pm.is_win) AS wins,
                   COUNT(pm.match_id) FILTER (WHERE NOT pm.is_win) AS losses,
                   p.place_from,
                   p.place_to,
                   p.eliminated_round,
                   p.prize_amount
            FROM player_matches pm
            JOIN tournaments tr ON tr.tournament_id = pm.tournament_id
            JOIN games g ON g.game_id = tr.game_id
            JOIN teams t ON t.team_id = pm.team_id
            LEFT JOIN placements p
              ON p.tournament_id = pm.tournament_id
             AND p.team_id = pm.team_id
            GROUP BY tr.tournament_id, tr.name, tr.status, tr.start_date, tr.end_date,
                     g.game_id, g.name, t.team_id, t.name, t.tag,
                     p.place_from, p.place_to, p.eliminated_round, p.prize_amount
            ORDER BY tr.start_date DESC, tr.tournament_id DESC
            """,
            (user_id,),
        )
        return cur.fetchall()


