"""Team rankings per game, team statistics, and head-to-head queries.

Spec: docs/stats.md (BS-006, BS-007, BS-009, FR-003, FR-004, FR-006)
"""

from __future__ import annotations

from typing import Any

import psycopg

from app.system.core.errors import NotFoundError, ValidationError
from app.system.core.guards import ensure_game_exists, ensure_team_exists

from .types import (
    HeadToHeadSummary,
    TeamPlacementHistoryRow,
    TeamRankingRow,
    TeamStatsRow,
)


def get_team_rankings(
    conn: psycopg.Connection[Any],
    game_id: int,
) -> list[TeamRankingRow]:
    """Return team rankings for a game ordered by wins, win rate, then name (FR-003)."""
    ensure_game_exists(conn, game_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH match_sides AS (
                SELECT m.team1_id AS team_id,
                       CASE WHEN m.winner_team_id = m.team1_id THEN 1 ELSE 0 END AS is_win
                FROM matches m
                JOIN tournaments tr ON tr.tournament_id = m.tournament_id
                WHERE tr.game_id = %s
                  AND m.status = 'completed'

                UNION ALL

                SELECT m.team2_id AS team_id,
                       CASE WHEN m.winner_team_id = m.team2_id THEN 1 ELSE 0 END AS is_win
                FROM matches m
                JOIN tournaments tr ON tr.tournament_id = m.tournament_id
                WHERE tr.game_id = %s
                  AND m.status = 'completed'
            ),
            aggregated AS (
                SELECT t.team_id,
                       t.name AS team_name,
                       t.tag AS team_tag,
                       t.status AS team_status,
                       COUNT(ms.team_id) AS matches_played,
                       COALESCE(SUM(ms.is_win), 0) AS wins,
                       COUNT(ms.team_id) - COALESCE(SUM(ms.is_win), 0) AS losses,
                       CASE
                           WHEN COUNT(ms.team_id) = 0 THEN 0.00::NUMERIC(5,2)
                           ELSE ROUND(
                               100.0 * COALESCE(SUM(ms.is_win), 0) / COUNT(ms.team_id),
                               2
                           )
                       END AS win_rate
                FROM teams t
                LEFT JOIN match_sides ms ON ms.team_id = t.team_id
                WHERE t.game_id = %s
                GROUP BY t.team_id, t.name, t.tag, t.status
            )
            SELECT DENSE_RANK() OVER (
                       ORDER BY wins DESC, win_rate DESC
                   ) AS rank,
                   team_id,
                   team_name,
                   team_tag,
                   team_status,
                   matches_played,
                   wins,
                   losses,
                   win_rate
            FROM aggregated
            ORDER BY rank ASC, team_name ASC, team_id ASC
            """,
            (game_id, game_id, game_id),
        )
        return cur.fetchall()


def get_team_stats(
    conn: psycopg.Connection[Any],
    team_id: int,
) -> TeamStatsRow:
    """Return aggregate statistics for a single team (active or disbanded) (FR-004)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            WITH team_matches AS (
                SELECT m.match_id,
                       m.tournament_id,
                       (m.winner_team_id = %s) AS is_win
                FROM matches m
                WHERE m.status = 'completed'
                  AND %s IN (m.team1_id, m.team2_id)
            ),
            team_placements AS (
                SELECT MIN(p.place_from) AS best_place,
                       COUNT(*) FILTER (WHERE p.place_from = 1) AS championships,
                       COALESCE(SUM(pt.prize_amount), 0.00::NUMERIC(12,2)) AS total_prize
                FROM placements p
                JOIN placement_tiers pt
                  ON pt.tournament_id = p.tournament_id
                 AND pt.place_from = p.place_from
                WHERE p.team_id = %s
            )
            SELECT t.team_id,
                   t.name AS team_name,
                   t.tag AS team_tag,
                   t.status AS team_status,
                   g.game_id,
                   g.name AS game_name,
                   COUNT(tm.match_id) AS matches_played,
                   COUNT(tm.match_id) FILTER (WHERE tm.is_win) AS wins,
                   COUNT(tm.match_id) FILTER (WHERE NOT tm.is_win) AS losses,
                   CASE
                       WHEN COUNT(tm.match_id) = 0 THEN 0.00::NUMERIC(5,2)
                       ELSE ROUND(
                           100.0 * COUNT(tm.match_id) FILTER (WHERE tm.is_win)
                           / COUNT(tm.match_id),
                           2
                       )
                   END AS win_rate,
                   COUNT(DISTINCT tm.tournament_id) AS tournaments_played,
                   tp.best_place,
                   COALESCE(tp.championships, 0) AS championships,
                   tp.total_prize
            FROM teams t
            JOIN games g ON g.game_id = t.game_id
            LEFT JOIN team_matches tm ON TRUE
            CROSS JOIN team_placements tp
            WHERE t.team_id = %s
            GROUP BY t.team_id, t.name, t.tag, t.status, g.game_id, g.name,
                     tp.best_place, tp.championships, tp.total_prize
            """,
            (team_id, team_id, team_id, team_id),
        )
        row = cur.fetchone()
        if row is None:
            raise NotFoundError(f"Team {team_id} does not exist.")
        return row


def get_team_placement_history(
    conn: psycopg.Connection[Any],
    team_id: int,
) -> list[TeamPlacementHistoryRow]:
    """Return recorded final placements and prizes earned by a team (FR-004)."""
    ensure_team_exists(conn, team_id)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT tr.tournament_id,
                   tr.name AS tournament_name,
                   tr.start_date,
                   tr.end_date,
                   p.place_from,
                   pt.place_to,
                   pt.eliminated_round,
                   pt.prize_amount,
                   p.recorded_at
            FROM placements p
            JOIN placement_tiers pt
              ON pt.tournament_id = p.tournament_id
             AND pt.place_from = p.place_from
            JOIN tournaments tr ON tr.tournament_id = p.tournament_id
            WHERE p.team_id = %s
            ORDER BY tr.start_date DESC, tr.tournament_id DESC
            """,
            (team_id,),
        )
        return cur.fetchall()


def get_head_to_head(
    conn: psycopg.Connection[Any],
    team1_id: int,
    team2_id: int,
) -> HeadToHeadSummary:
    """Return head-to-head summary and completed match list for two distinct teams (FR-006)."""
    if team1_id == team2_id:
        raise ValidationError("Head-to-head comparison requires two different teams.")

    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT team_id, name, tag
            FROM teams
            WHERE team_id IN (%s, %s)
            """,
            (team1_id, team2_id),
        )
        teams_by_id = {row["team_id"]: row for row in cur.fetchall()}
        if team1_id not in teams_by_id:
            raise NotFoundError(f"Team {team1_id} does not exist.")
        if team2_id not in teams_by_id:
            raise NotFoundError(f"Team {team2_id} does not exist.")

        cur.execute(
            """
            SELECT COUNT(*) AS matches_played,
                   COALESCE(
                       SUM(CASE WHEN m.winner_team_id = %s THEN 1 ELSE 0 END),
                       0
                   ) AS team1_wins,
                   COALESCE(
                       SUM(CASE WHEN m.winner_team_id = %s THEN 1 ELSE 0 END),
                       0
                   ) AS team2_wins,
                   COALESCE(
                       SUM(
                           CASE
                               WHEN m.team1_id = %s THEN m.team1_score
                               ELSE m.team2_score
                           END
                       ),
                       0
                   ) AS team1_total_score,
                   COALESCE(
                       SUM(
                           CASE
                               WHEN m.team1_id = %s THEN m.team1_score
                               ELSE m.team2_score
                           END
                       ),
                       0
                   ) AS team2_total_score
            FROM matches m
            WHERE m.status = 'completed'
              AND (
                  (m.team1_id = %s AND m.team2_id = %s)
                  OR (m.team1_id = %s AND m.team2_id = %s)
              )
            """,
            (
                team1_id,
                team2_id,
                team1_id,
                team2_id,
                team1_id,
                team2_id,
                team2_id,
                team1_id,
            ),
        )
        summary = cur.fetchone()

        cur.execute(
            """
            SELECT m.match_id,
                   m.tournament_id,
                   tr.name AS tournament_name,
                   m.round_no,
                   m.match_no,
                   m.best_of,
                   m.team1_id,
                   m.team2_id,
                   m.team1_score,
                   m.team2_score,
                   m.winner_team_id,
                   m.completed_at
            FROM matches m
            JOIN tournaments tr ON tr.tournament_id = m.tournament_id
            WHERE m.status = 'completed'
              AND (
                  (m.team1_id = %s AND m.team2_id = %s)
                  OR (m.team1_id = %s AND m.team2_id = %s)
              )
            ORDER BY COALESCE(m.completed_at, tr.start_date::TIMESTAMPTZ) DESC,
                     m.match_id DESC
            """,
            (team1_id, team2_id, team2_id, team1_id),
        )
        matches = cur.fetchall()

    t1 = teams_by_id[team1_id]
    t2 = teams_by_id[team2_id]
    return {
        "team1_id": t1["team_id"],
        "team1_name": t1["name"],
        "team1_tag": t1["tag"],
        "team2_id": t2["team_id"],
        "team2_name": t2["name"],
        "team2_tag": t2["tag"],
        "matches_played": int(summary["matches_played"]),
        "team1_wins": int(summary["team1_wins"]),
        "team2_wins": int(summary["team2_wins"]),
        "team1_total_score": int(summary["team1_total_score"]),
        "team2_total_score": int(summary["team2_total_score"]),
        "matches": matches,
    }
