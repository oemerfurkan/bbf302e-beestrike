"""Unified player activity feed query (Complex Query Q-03).

Owner:  Ömer Furkan Yürük
Tables: team_memberships, teams, games, registrations, tournaments, matches
Spec:   docs/users.md (FR-011)
"""

from __future__ import annotations

from typing import Any

import psycopg

from .types import PlayerActivityRow


def get_player_activity(
    conn: psycopg.Connection[Any],
    user_id: int,
) -> list[PlayerActivityRow]:
    """Return a player's unified activity timeline: teams, registrations, and matches (FR-011, Q-03).

    Combines the three activity types via UNION ALL, enforcing the roster date-range
    condition (event time between joined_at and left_at), ordered newest first.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT 'team_membership' AS activity_type,
                   tm.joined_at AS activity_at,
                   g.name AS game_name,
                   t.team_id,
                   t.name AS team_name,
                   t.tag AS team_tag,
                   NULL::INTEGER AS tournament_id,
                   NULL::VARCHAR(120) AS tournament_name,
                   NULL::INTEGER AS match_id,
                   CASE
                       WHEN tm.left_at IS NULL THEN 'active'
                       ELSE COALESCE(tm.leave_reason, 'left')
                   END AS status,
                   CASE
                       WHEN t.captain_id = tm.user_id AND tm.left_at IS NULL THEN 'captain'
                       ELSE 'member'
                   END AS details
            FROM team_memberships tm
            JOIN teams t ON t.team_id = tm.team_id
            JOIN games g ON g.game_id = t.game_id
            WHERE tm.user_id = %s

            UNION ALL

            SELECT 'registration' AS activity_type,
                   reg.registered_at AS activity_at,
                   g.name AS game_name,
                   t.team_id,
                   t.name AS team_name,
                   t.tag AS team_tag,
                   tr.tournament_id,
                   tr.name AS tournament_name,
                   NULL::INTEGER AS match_id,
                   reg.status AS status,
                   CASE
                       WHEN reg.seed IS NOT NULL THEN 'seed #' || reg.seed::TEXT
                       ELSE NULL
                   END AS details
            FROM team_memberships tm
            JOIN teams t ON t.team_id = tm.team_id
            JOIN games g ON g.game_id = t.game_id
            JOIN registrations reg ON reg.team_id = t.team_id
            JOIN tournaments tr ON tr.tournament_id = reg.tournament_id
            WHERE tm.user_id = %s
              AND reg.registered_at >= tm.joined_at
              AND (tm.left_at IS NULL OR reg.registered_at <= tm.left_at)

            UNION ALL

            SELECT 'match' AS activity_type,
                   COALESCE(m.completed_at, m.scheduled_at, tr.start_date::TIMESTAMPTZ) AS activity_at,
                   g.name AS game_name,
                   t.team_id,
                   t.name AS team_name,
                   t.tag AS team_tag,
                   tr.tournament_id,
                   tr.name AS tournament_name,
                   m.match_id,
                   m.status AS status,
                   CASE
                       WHEN m.status = 'completed' AND m.winner_team_id = tm.team_id THEN 'won'
                       WHEN m.status = 'completed' THEN 'lost'
                       ELSE m.status
                   END AS details
            FROM team_memberships tm
            JOIN teams t ON t.team_id = tm.team_id
            JOIN games g ON g.game_id = t.game_id
            JOIN matches m ON tm.team_id IN (m.team1_id, m.team2_id)
            JOIN tournaments tr ON tr.tournament_id = m.tournament_id
            WHERE tm.user_id = %s
              AND m.status <> 'bye'
              AND COALESCE(m.completed_at, m.scheduled_at, tr.start_date::TIMESTAMPTZ) >= tm.joined_at
              AND (
                  tm.left_at IS NULL
                  OR COALESCE(m.completed_at, m.scheduled_at, tr.start_date::TIMESTAMPTZ) <= tm.left_at
              )

            ORDER BY activity_at DESC, activity_type ASC
            """,
            (user_id, user_id, user_id),
        )
        return cur.fetchall()
