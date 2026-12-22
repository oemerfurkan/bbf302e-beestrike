"""Admin & Organizer dashboard summary queries and the public platform overview.

Spec: docs/stats.md (BS-006, FR-007, FR-008)
"""

from __future__ import annotations

from typing import Any

import psycopg

from .types import DashboardGameRow, PlatformOverview


def get_platform_overview(conn: psycopg.Connection[Any]) -> PlatformOverview:
    """Return platform-wide public headline counters for the landing page (FR-008).

    Only aggregate, non-personal figures are returned so the result is safe to show
    to guests:
      * ``active_players``      — active user accounts that own a player profile
      * ``active_teams``        — teams whose status is ``'active'``
      * ``games``               — supported games
      * ``open_tournaments``    — tournaments in ``'registration_open'``
      * ``live_tournaments``    — tournaments in ``'ongoing'``
      * ``finished_tournaments``— tournaments in ``'finished'``
      * ``matches_played``      — completed, non-bye matches
      * ``prize_awarded``       — sum of prize payouts awarded to placed teams in finished tournaments
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                (
                    SELECT COUNT(*)
                    FROM users u
                    JOIN player_profiles pp ON pp.user_id = u.user_id
                    WHERE u.is_active
                ) AS active_players,
                (
                    SELECT COUNT(*) FROM teams WHERE status = 'active'
                ) AS active_teams,
                (
                    SELECT COUNT(*) FROM games
                ) AS games,
                COUNT(*) FILTER (WHERE tr.status = 'registration_open') AS open_tournaments,
                COUNT(*) FILTER (WHERE tr.status = 'ongoing') AS live_tournaments,
                COUNT(*) FILTER (WHERE tr.status = 'finished') AS finished_tournaments,
                (
                    SELECT COUNT(*)
                    FROM matches m
                    WHERE m.status = 'completed'
                ) AS matches_played,
                (
                    SELECT COALESCE(SUM(pt.prize_amount), 0)
                    FROM placements p
                    JOIN placement_tiers pt
                      ON pt.tournament_id = p.tournament_id
                     AND pt.place_from = p.place_from
                    JOIN tournaments ft ON ft.tournament_id = p.tournament_id
                    WHERE ft.status = 'finished'
                ) AS prize_awarded
            FROM tournaments tr
            """
        )
        return cur.fetchone()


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
