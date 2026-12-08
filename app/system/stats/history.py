"""Tournament history and append-only status timeline queries.

Spec: docs/stats.md (BS-005, FR-002)
"""
from __future__ import annotations

from typing import Any

import psycopg

from app.system.core.errors import ValidationError
from app.system.core.guards import ensure_tournament_exists

from .types import TournamentHistoryRow, TournamentStatusHistoryRow

_PAST_TOURNAMENT_STATUSES = ("finished", "cancelled")


def get_tournament_status_history(
    conn: psycopg.Connection[Any],
    tournament_id: int,
) -> list[TournamentStatusHistoryRow]:
    """Return the append-only chronological status timeline of a tournament (FR-002)."""
    ensure_tournament_exists(conn, tournament_id)
    with conn.cursor() as cur:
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


def list_tournament_history(
    conn: psycopg.Connection[Any],
    game_id: int | None = None,
    status: str | None = None,
) -> list[TournamentHistoryRow]:
    """Return finished and cancelled tournaments with champion and end time (FR-002)."""
    if status is not None and status not in _PAST_TOURNAMENT_STATUSES:
        raise ValidationError(
            "History status filter must be 'finished' or 'cancelled'."
        )

    statuses = (status,) if status is not None else _PAST_TOURNAMENT_STATUSES

    with conn.cursor() as cur:
        if game_id is not None:
            cur.execute(
                """
                SELECT tr.tournament_id,
                       tr.name AS tournament_name,
                       g.game_id,
                       g.name AS game_name,
                       tr.status,
                       tr.start_date,
                       tr.end_date,
                       tr.prize_pool,
                       champ.team_id AS champion_team_id,
                       champ.team_name AS champion_team_name,
                       champ.team_tag AS champion_team_tag,
                       ended.ended_at
                FROM tournaments tr
                JOIN games g ON g.game_id = tr.game_id
                LEFT JOIN LATERAL (
                    SELECT p.team_id, t.name AS team_name, t.tag AS team_tag
                    FROM placements p
                    JOIN teams t ON t.team_id = p.team_id
                    WHERE p.tournament_id = tr.tournament_id
                      AND p.place_from = 1
                    LIMIT 1
                ) champ ON TRUE
                LEFT JOIN LATERAL (
                    SELECT h.changed_at AS ended_at
                    FROM tournament_status_history h
                    WHERE h.tournament_id = tr.tournament_id
                      AND h.new_status = tr.status
                    ORDER BY h.changed_at DESC, h.history_id DESC
                    LIMIT 1
                ) ended ON TRUE
                WHERE tr.status = ANY(%s)
                  AND tr.game_id = %s
                ORDER BY COALESCE(ended.ended_at, tr.end_date::TIMESTAMPTZ) DESC,
                         tr.tournament_id DESC
                """,
                (list(statuses), game_id),
            )
        else:
            cur.execute(
                """
                SELECT tr.tournament_id,
                       tr.name AS tournament_name,
                       g.game_id,
                       g.name AS game_name,
                       tr.status,
                       tr.start_date,
                       tr.end_date,
                       tr.prize_pool,
                       champ.team_id AS champion_team_id,
                       champ.team_name AS champion_team_name,
                       champ.team_tag AS champion_team_tag,
                       ended.ended_at
                FROM tournaments tr
                JOIN games g ON g.game_id = tr.game_id
                LEFT JOIN LATERAL (
                    SELECT p.team_id, t.name AS team_name, t.tag AS team_tag
                    FROM placements p
                    JOIN teams t ON t.team_id = p.team_id
                    WHERE p.tournament_id = tr.tournament_id
                      AND p.place_from = 1
                    LIMIT 1
                ) champ ON TRUE
                LEFT JOIN LATERAL (
                    SELECT h.changed_at AS ended_at
                    FROM tournament_status_history h
                    WHERE h.tournament_id = tr.tournament_id
                      AND h.new_status = tr.status
                    ORDER BY h.changed_at DESC, h.history_id DESC
                    LIMIT 1
                ) ended ON TRUE
                WHERE tr.status = ANY(%s)
                ORDER BY COALESCE(ended.ended_at, tr.end_date::TIMESTAMPTZ) DESC,
                         tr.tournament_id DESC
                """,
                (list(statuses),),
            )
        return cur.fetchall()
