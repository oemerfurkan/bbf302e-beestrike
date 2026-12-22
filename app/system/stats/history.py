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
_VALID_TOURNAMENT_STATUSES = (
    "draft",
    "registration_open",
    "registration_closed",
    "ongoing",
    "finished",
    "cancelled",
)
_MAX_NOTE_LENGTH = 300


def validate_status_note(note: str | None) -> str | None:
    """Validate and normalize an optional status-history note (max 300 chars)."""
    if note is None:
        return None
    if not isinstance(note, str):
        raise ValidationError("Note must be a string.")
    clean_note = note.strip() or None
    if clean_note is not None and len(clean_note) > _MAX_NOTE_LENGTH:
        raise ValidationError(
            f"Note must be at most {_MAX_NOTE_LENGTH} characters."
        )
    return clean_note


def record_status_change(
    conn: psycopg.Connection[Any],
    *,
    tournament_id: int,
    old_status: str | None,
    new_status: str,
    changed_by: int,
    note: str | None = None,
) -> int:
    """Append a row to ``tournament_status_history`` inside the caller's transaction (BS-005).

    Validates status values, transition distinctness, and optional note length (<= 300).
    """
    if new_status not in _VALID_TOURNAMENT_STATUSES:
        raise ValidationError(f"Invalid tournament status: '{new_status}'.")
    if old_status is not None and old_status not in _VALID_TOURNAMENT_STATUSES:
        raise ValidationError(f"Invalid previous tournament status: '{old_status}'.")
    if old_status == new_status:
        raise ValidationError("Status transition must change the tournament status.")

    clean_note = validate_status_note(note)

    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO tournament_status_history
                (tournament_id, old_status, new_status, changed_by, note)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING history_id
            """,
            (tournament_id, old_status, new_status, changed_by, clean_note),
        )
        return int(cur.fetchone()["history_id"])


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
