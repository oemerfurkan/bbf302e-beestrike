"""Game catalog rules (FR-001 to FR-004; BS-001, BS-002).

All queries are raw, parameterized SQL through psycopg 3 (no ORM, no Flask).
"""

from __future__ import annotations

from typing import Any

import psycopg

from app.system.core.errors import (
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ValidationError,
)

from .types import GameRow


def _validate_game_fields(
    name: str, genre: str | None, team_size: int
) -> tuple[str, str | None, int]:
    if not isinstance(name, str):
        raise ValidationError("name is required")
    cleaned_name = name.strip()
    if not cleaned_name:
        raise ValidationError("name is required")
    if len(cleaned_name) > 80:
        raise ValidationError("name must be at most 80 characters")

    cleaned_genre: str | None = None
    if genre is not None:
        if not isinstance(genre, str):
            raise ValidationError("genre must be a string")
        g = genre.strip()
        if g:
            if len(g) > 40:
                raise ValidationError("genre must be at most 40 characters")
            cleaned_genre = g

    if (
        not isinstance(team_size, int)
        or isinstance(team_size, bool)
        or not (1 <= team_size <= 10)
    ):
        raise ValidationError("team_size must be an integer between 1 and 10")

    return cleaned_name, cleaned_genre, team_size


def list_games(conn: psycopg.Connection[Any]) -> list[GameRow]:
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT game_id, name, genre, team_size, created_at
            FROM games
            ORDER BY name ASC
            """
        )
        return list(cur.fetchall())


def create_game(
    conn: psycopg.Connection[Any],
    *,
    name: str,
    genre: str | None,
    team_size: int,
) -> GameRow:
    cleaned_name, cleaned_genre, size = _validate_game_fields(name, genre, team_size)

    try:
        with conn.transaction():
            with conn.cursor() as cur:
                # BS-001: Case-insensitive game name uniqueness
                cur.execute(
                    "SELECT 1 FROM games WHERE LOWER(name) = LOWER(%s) LIMIT 1",
                    (cleaned_name,),
                )
                if cur.fetchone() is not None:
                    raise ConflictError("a game with this name already exists")

                cur.execute(
                    """
                    INSERT INTO games (name, genre, team_size)
                    VALUES (%s, %s, %s)
                    RETURNING game_id, name, genre, team_size, created_at
                    """,
                    (cleaned_name, cleaned_genre, size),
                )
                return cur.fetchone()
    except psycopg.errors.UniqueViolation as exc:
        raise ConflictError("a game with this name already exists") from exc


def update_game(
    conn: psycopg.Connection[Any],
    game_id: int,
    *,
    name: str,
    genre: str | None,
    team_size: int,
) -> GameRow:
    cleaned_name, cleaned_genre, size = _validate_game_fields(name, genre, team_size)

    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT game_id, name, genre, team_size
                    FROM games
                    WHERE game_id = %s
                    FOR UPDATE
                    """,
                    (game_id,),
                )
                existing = cur.fetchone()
                if existing is None:
                    raise NotFoundError("game not found")

                cur.execute(
                    """
                    SELECT 1
                    FROM games
                    WHERE LOWER(name) = LOWER(%s) AND game_id <> %s
                    LIMIT 1
                    """,
                    (cleaned_name, game_id),
                )
                if cur.fetchone() is not None:
                    raise ConflictError("a game with this name already exists")

                if size != existing["team_size"]:
                    cur.execute(
                        """
                        SELECT 1
                        FROM tournaments
                        WHERE game_id = %s
                          AND status NOT IN ('finished', 'cancelled')
                        LIMIT 1
                        """,
                        (game_id,),
                    )
                    if cur.fetchone() is not None:
                        raise BusinessRuleError(
                            "cannot change team_size while an active tournament exists for this game"
                        )

                    cur.execute(
                        """
                        SELECT COALESCE(MAX(roster_count), 0) AS max_roster
                        FROM (
                            SELECT COUNT(tm.membership_id) AS roster_count
                            FROM teams t
                            LEFT JOIN team_memberships tm
                              ON tm.team_id = t.team_id AND tm.left_at IS NULL
                            WHERE t.game_id = %s AND t.status = 'active'
                            GROUP BY t.team_id
                        ) sub
                        """,
                        (game_id,),
                    )
                    max_roster = cur.fetchone()["max_roster"]
                    if size < max_roster:
                        raise BusinessRuleError(
                            f"team_size cannot be lower than the largest active roster ({max_roster})"
                        )

                cur.execute(
                    """
                    UPDATE games
                    SET name = %s, genre = %s, team_size = %s
                    WHERE game_id = %s
                    RETURNING game_id, name, genre, team_size, created_at
                    """,
                    (cleaned_name, cleaned_genre, size, game_id),
                )
                return cur.fetchone()
    except psycopg.errors.UniqueViolation as exc:
        raise ConflictError("a game with this name already exists") from exc


def delete_game(conn: psycopg.Connection[Any], game_id: int) -> None:
    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                "SELECT game_id FROM games WHERE game_id = %s FOR UPDATE",
                (game_id,),
            )
            if cur.fetchone() is None:
                raise NotFoundError("game not found")

            cur.execute("SELECT 1 FROM teams WHERE game_id = %s LIMIT 1", (game_id,))
            if cur.fetchone() is not None:
                raise BusinessRuleError("cannot delete game because teams reference it")

            cur.execute(
                "SELECT 1 FROM tournaments WHERE game_id = %s LIMIT 1", (game_id,)
            )
            if cur.fetchone() is not None:
                raise BusinessRuleError(
                    "cannot delete game because tournaments reference it"
                )

            cur.execute("DELETE FROM games WHERE game_id = %s", (game_id,))
