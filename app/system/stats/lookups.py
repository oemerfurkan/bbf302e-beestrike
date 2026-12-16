"""Read-only lookup helpers supporting Stats UI filters and tournament headers.

Spec: docs/stats.md (FR-001 to FR-007)
"""
from __future__ import annotations

from typing import Any

import psycopg


def list_games(conn: psycopg.Connection[Any]) -> list[dict[str, Any]]:
    """Return all games ordered alphabetically for UI filter dropdowns."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT game_id, name, genre, team_size
            FROM games
            ORDER BY name ASC
            """
        )
        return cur.fetchall()


def list_teams(
    conn: psycopg.Connection[Any],
    game_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return teams (optionally filtered by game) for H2H and stats selectors."""
    with conn.cursor() as cur:
        if game_id is not None:
            cur.execute(
                """
                SELECT t.team_id,
                       t.name,
                       t.tag,
                       t.status,
                       g.game_id,
                       g.name AS game_name
                FROM teams t
                JOIN games g ON g.game_id = t.game_id
                WHERE t.game_id = %s
                ORDER BY t.status ASC, t.name ASC
                """,
                (game_id,),
            )
        else:
            cur.execute(
                """
                SELECT t.team_id,
                       t.name,
                       t.tag,
                       t.status,
                       g.game_id,
                       g.name AS game_name
                FROM teams t
                JOIN games g ON g.game_id = t.game_id
                ORDER BY g.name ASC, t.status ASC, t.name ASC
                """
            )
        return cur.fetchall()


def list_players(conn: psycopg.Connection[Any]) -> list[dict[str, Any]]:
    """Return users with optional profile info for player statistics directory."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT u.user_id,
                   u.username,
                   u.is_active,
                   pp.gamertag,
                   pp.country_code
            FROM users u
            LEFT JOIN player_profiles pp ON pp.user_id = u.user_id
            ORDER BY u.username ASC
            """
        )
        return cur.fetchall()


def get_tournament_header(
    conn: psycopg.Connection[Any],
    tournament_id: int,
) -> dict[str, Any] | None:
    """Return core tournament metadata for placements/timeline pages."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT tr.tournament_id,
                   tr.name AS tournament_name,
                   tr.description,
                   tr.status,
                   tr.start_date,
                   tr.end_date,
                   tr.max_teams,
                   tr.prize_pool,
                   tr.organizer_id,
                   u.username AS organizer_username,
                   g.game_id,
                   g.name AS game_name
            FROM tournaments tr
            JOIN games g ON g.game_id = tr.game_id
            JOIN users u ON u.user_id = tr.organizer_id
            WHERE tr.tournament_id = %s
            """,
            (tournament_id,),
        )
        return cur.fetchone()


def list_ongoing_tournaments(
    conn: psycopg.Connection[Any],
    organizer_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return ongoing tournaments (optionally scoped to an organizer) with match progress."""
    with conn.cursor() as cur:
        if organizer_id is not None:
            cur.execute(
                """
                SELECT tr.tournament_id,
                       tr.name AS tournament_name,
                       tr.organizer_id,
                       u.username AS organizer_username,
                       g.name AS game_name,
                       tr.prize_pool,
                       COUNT(m.match_id) FILTER (WHERE m.status <> 'bye') AS total_matches,
                       COUNT(m.match_id) FILTER (WHERE m.status = 'completed') AS completed_matches
                FROM tournaments tr
                JOIN games g ON g.game_id = tr.game_id
                JOIN users u ON u.user_id = tr.organizer_id
                LEFT JOIN matches m ON m.tournament_id = tr.tournament_id
                WHERE tr.status = 'ongoing'
                  AND tr.organizer_id = %s
                GROUP BY tr.tournament_id, tr.name, tr.organizer_id, u.username,
                         g.name, tr.prize_pool
                ORDER BY tr.start_date DESC, tr.tournament_id DESC
                """,
                (organizer_id,),
            )
        else:
            cur.execute(
                """
                SELECT tr.tournament_id,
                       tr.name AS tournament_name,
                       tr.organizer_id,
                       u.username AS organizer_username,
                       g.name AS game_name,
                       tr.prize_pool,
                       COUNT(m.match_id) FILTER (WHERE m.status <> 'bye') AS total_matches,
                       COUNT(m.match_id) FILTER (WHERE m.status = 'completed') AS completed_matches
                FROM tournaments tr
                JOIN games g ON g.game_id = tr.game_id
                JOIN users u ON u.user_id = tr.organizer_id
                LEFT JOIN matches m ON m.tournament_id = tr.tournament_id
                WHERE tr.status = 'ongoing'
                GROUP BY tr.tournament_id, tr.name, tr.organizer_id, u.username,
                         g.name, tr.prize_pool
                ORDER BY tr.start_date DESC, tr.tournament_id DESC
                """
            )
        return cur.fetchall()
