"""Reusable entity existence guards shared across System packages.

All queries are raw, parameterized SQL through psycopg 3 (no ORM, no Flask).
"""

from __future__ import annotations

from typing import Any

import psycopg

from .errors import NotFoundError


def ensure_user_exists(conn: psycopg.Connection[Any], user_id: int) -> None:
    """Raise NotFoundError if no user exists with ``user_id``."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM users WHERE user_id = %s", (user_id,))
        if cur.fetchone() is None:
            raise NotFoundError(f"User {user_id} does not exist.")


def ensure_game_exists(conn: psycopg.Connection[Any], game_id: int) -> None:
    """Raise NotFoundError if no game exists with ``game_id``."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM games WHERE game_id = %s", (game_id,))
        if cur.fetchone() is None:
            raise NotFoundError(f"Game {game_id} does not exist.")


def ensure_team_exists(conn: psycopg.Connection[Any], team_id: int) -> None:
    """Raise NotFoundError if no team exists with ``team_id``."""
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM teams WHERE team_id = %s", (team_id,))
        if cur.fetchone() is None:
            raise NotFoundError(f"Team {team_id} does not exist.")


def ensure_tournament_exists(conn: psycopg.Connection[Any], tournament_id: int) -> None:
    """Raise NotFoundError if no tournament exists with ``tournament_id``."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT 1 FROM tournaments WHERE tournament_id = %s",
            (tournament_id,),
        )
        if cur.fetchone() is None:
            raise NotFoundError(f"Tournament {tournament_id} does not exist.")
