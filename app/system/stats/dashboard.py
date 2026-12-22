"""Admin & Organizer dashboard summary queries.

Spec: docs/stats.md (BS-006, FR-007)
"""

from __future__ import annotations

from typing import Any

import psycopg

from .types import DashboardGameRow


def get_dashboard_summary(
    conn: psycopg.Connection[Any],
) -> list[DashboardGameRow]:
    """Return per-game tournament status breakdown and active team counts (FR-007)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT g.game_id,
                   g.name AS game_name,
                   g.genre,
                   g.team_size,
                   (
                       SELECT COUNT(*)
                       FROM teams tm
                       WHERE tm.game_id = g.game_id
                         AND tm.status = 'active'
                   ) AS active_teams,
                   COUNT(tr.tournament_id) AS total_tournaments,
                   COUNT(tr.tournament_id) FILTER (
                       WHERE tr.status = 'draft'
                   ) AS draft_tournaments,
                   COUNT(tr.tournament_id) FILTER (
                       WHERE tr.status = 'registration_open'
                   ) AS registration_open_tournaments,
                   COUNT(tr.tournament_id) FILTER (
                       WHERE tr.status = 'registration_closed'
                   ) AS registration_closed_tournaments,
                   COUNT(tr.tournament_id) FILTER (
                       WHERE tr.status = 'ongoing'
                   ) AS ongoing_tournaments,
                   COUNT(tr.tournament_id) FILTER (
                       WHERE tr.status = 'finished'
                   ) AS finished_tournaments,
                   COUNT(tr.tournament_id) FILTER (
                       WHERE tr.status = 'cancelled'
                   ) AS cancelled_tournaments
            FROM games g
            LEFT JOIN tournaments tr ON tr.game_id = g.game_id
            GROUP BY g.game_id, g.name, g.genre, g.team_size
            ORDER BY g.name ASC
            """
        )
        return cur.fetchall()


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
        return list(cur.fetchall())
