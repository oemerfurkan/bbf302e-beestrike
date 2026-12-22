"""Public player profile read and upsert operations.

Owner:  Ömer Furkan Yürük
Tables: player_profiles, users
Spec:   docs/users.md (BS-002, BS-006, BS-007, FR-001, FR-010)
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

import psycopg
from psycopg import errors as pg_errors

from app.system.core.errors import ConflictError, NotFoundError, ValidationError

from .types import PlayerDirectoryRow, PlayerProfileRow

_COUNTRY_CODE_RE = re.compile(r"^[A-Z]{2}$")


def list_players_directory(
    conn: psycopg.Connection[Any],
) -> list[PlayerDirectoryRow]:
    """Return all users with optional public profile info for player directory views."""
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
        return list(cur.fetchall())


def get_player_profile(
    conn: psycopg.Connection[Any],
    user_id: int,
) -> PlayerProfileRow | None:
    """Return a user's public player profile, or None if no profile exists yet (FR-001, FR-010)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT pp.user_id,
                   u.username,
                   pp.gamertag,
                   pp.country_code,
                   pp.birth_date,
                   pp.bio,
                   pp.updated_at
            FROM player_profiles pp
            JOIN users u ON u.user_id = pp.user_id
            WHERE pp.user_id = %s
            """,
            (user_id,),
        )
        return cur.fetchone()


def upsert_player_profile(
    conn: psycopg.Connection[Any],
    user_id: int,
    gamertag: str,
    country_code: str | None = None,
    birth_date: date | str | None = None,
    bio: str | None = None,
) -> PlayerProfileRow:
    """Create or update a player's public profile using INSERT ... ON CONFLICT DO UPDATE (FR-010)."""
    if not isinstance(gamertag, str):
        raise ValidationError("Gamertag must be a string.")
    clean_gamertag = gamertag.strip()
    if not clean_gamertag or len(clean_gamertag) > 30:
        raise ValidationError("Gamertag is required and must be at most 30 characters.")

    clean_country: str | None = None
    if country_code is not None and str(country_code).strip() != "":
        clean_country = str(country_code).strip().upper()
        if not _COUNTRY_CODE_RE.match(clean_country):
            raise ValidationError(
                "Country code must be a 2-letter ISO 3166-1 alpha-2 code (e.g. TR, US)."
            )

    clean_birth_date: date | None = None
    if birth_date is not None and birth_date != "":
        if isinstance(birth_date, str):
            try:
                clean_birth_date = date.fromisoformat(birth_date)
            except ValueError as exc:
                raise ValidationError(
                    "Birth date must be in YYYY-MM-DD format."
                ) from exc
        else:
            clean_birth_date = birth_date
        if clean_birth_date >= date.today():
            raise ValidationError("Birth date must be in the past.")

    clean_bio = bio.strip() if isinstance(bio, str) else None
    if clean_bio is not None and len(clean_bio) > 500:
        raise ValidationError("Bio must be at most 500 characters.")

    try:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO player_profiles
                    (user_id, gamertag, country_code, birth_date, bio, updated_at)
                VALUES (%s, %s, %s, %s, %s, now())
                ON CONFLICT (user_id) DO UPDATE
                SET gamertag     = EXCLUDED.gamertag,
                    country_code = EXCLUDED.country_code,
                    birth_date   = EXCLUDED.birth_date,
                    bio          = EXCLUDED.bio,
                    updated_at   = now()
                RETURNING user_id, gamertag, country_code, birth_date, bio, updated_at
                """,
                (user_id, clean_gamertag, clean_country, clean_birth_date, clean_bio),
            )
            profile = cur.fetchone()
            cur.execute("SELECT username FROM users WHERE user_id = %s", (user_id,))
            user = cur.fetchone()
    except pg_errors.UniqueViolation as exc:
        raise ConflictError("Gamertag is already taken.") from exc
    except pg_errors.ForeignKeyViolation as exc:
        raise NotFoundError(f"User {user_id} does not exist.") from exc
    except pg_errors.CheckViolation as exc:
        raise ValidationError(
            "Profile fields violated a validation constraint."
        ) from exc

    return {
        "user_id": profile["user_id"],
        "username": user["username"],
        "gamertag": profile["gamertag"],
        "country_code": profile["country_code"],
        "birth_date": profile["birth_date"],
        "bio": profile["bio"],
        "updated_at": profile["updated_at"],
    }
