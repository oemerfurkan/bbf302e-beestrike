"""Player career statistics and per-tournament history queries.

Spec: docs/stats.md (BS-006, BS-007, BS-008, FR-005)
"""

from __future__ import annotations

from typing import Any

import psycopg

from app.system.core.errors import NotFoundError
from app.system.core.guards import ensure_user_exists

from .types import PlayerStatsRow, PlayerTournamentHistoryRow


def get_player_stats(
    conn: psycopg.Connection[Any],
    user_id: int,
) -> PlayerStatsRow:
    """Return aggregate career statistics for a player (FR-005).

    Only completed non-bye matches where the player was on the team's roster
    at the match timestamp (between ``joined_at`` and ``left_at``) are counted.
    """
    with conn.cursor() as cur:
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
                       WHEN COUNT(pm.match_id) = 0 THEN 0.00::NUMERIC(5,2)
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
        row = cur.fetchone()
        if row is None:
            raise NotFoundError(f"User {user_id} does not exist.")
        return row


def get_player_tournament_history(
    conn: psycopg.Connection[Any],
    user_id: int,
) -> list[PlayerTournamentHistoryRow]:
    """Return a player's per-tournament match counts and final placements (FR-005)."""
    ensure_user_exists(conn, user_id)
    with conn.cursor() as cur:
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
                   pt.place_to,
                   pt.eliminated_round,
                   pt.prize_amount
            FROM player_matches pm
            JOIN tournaments tr ON tr.tournament_id = pm.tournament_id
            JOIN games g ON g.game_id = tr.game_id
            JOIN teams t ON t.team_id = pm.team_id
            LEFT JOIN placements p
              ON p.tournament_id = pm.tournament_id
             AND p.team_id = pm.team_id
            LEFT JOIN placement_tiers pt
              ON pt.tournament_id = p.tournament_id
             AND pt.place_from = p.place_from
            GROUP BY tr.tournament_id, tr.name, tr.status, tr.start_date, tr.end_date,
                     g.game_id, g.name, t.team_id, t.name, t.tag,
                     p.place_from, pt.place_to, pt.eliminated_round, pt.prize_amount
            ORDER BY tr.start_date DESC, tr.tournament_id DESC
            """,
            (user_id,),
        )
        return cur.fetchall()
