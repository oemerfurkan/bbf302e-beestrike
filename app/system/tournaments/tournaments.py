"""Tournament CRUD and status transitions (Flask-free domain logic).

Owner:  Muhammet Ahmet Saydam / Mehmet Raşit Arda
Tables: tournaments, tournament_status_history
Spec:   docs/tournaments.md (FR-001..FR-012)

All functions accept a psycopg3 Connection with row_factory=dict_row and raise
DomainError subclasses; never import Flask here.
"""
from __future__ import annotations

from datetime import date as _date
from decimal import Decimal
from typing import Any

import psycopg

from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    NotFoundError,
    ValidationError,
)
from app.system.core.guards import ensure_game_exists


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _require_tournament(cur, tournament_id: int) -> dict[str, Any]:
    cur.execute(
        """
        SELECT tournament_id, game_id, organizer_id, name, description,
               status, start_date, end_date, max_teams, prize_pool, created_at
        FROM tournaments
        WHERE tournament_id = %s
        FOR UPDATE
        """,
        (tournament_id,),
    )
    row = cur.fetchone()
    if row is None:
        raise NotFoundError(f"Tournament {tournament_id} does not exist.")
    return row


def _require_organizer(tournament: dict[str, Any], actor_user_id: int) -> None:
    if tournament["organizer_id"] != actor_user_id:
        raise AuthorizationError(
            "Only the assigned organizer can perform this action."
        )


def _record_status_change(
    cur,
    tournament_id: int,
    old_status: str | None,
    new_status: str,
    changed_by: int,
    note: str | None = None,
) -> None:
    cur.execute(
        """
        INSERT INTO tournament_status_history
            (tournament_id, old_status, new_status, changed_by, note)
        VALUES (%s, %s, %s, %s, %s)
        """,
        (tournament_id, old_status, new_status, changed_by, note),
    )


# ---------------------------------------------------------------------------
# Read operations
# ---------------------------------------------------------------------------

def list_tournaments(
    conn: psycopg.Connection[Any],
    *,
    game_id: int | None = None,
    status: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict[str, Any]]:
    """Return tournaments matching the given filters."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                t.tournament_id,
                t.name,
                t.description,
                t.game_id,
                g.name AS game_name,
                t.organizer_id,
                u.username AS organizer_username,
                t.status,
                t.start_date,
                t.end_date,
                t.max_teams,
                t.prize_pool,
                t.created_at
            FROM tournaments t
            JOIN games g ON g.game_id = t.game_id
            JOIN users u ON u.user_id = t.organizer_id
            WHERE (%s::integer IS NULL OR t.game_id = %s::integer)
              AND (%s::text IS NULL OR t.status = %s::text)
              AND (%s::date IS NULL OR t.start_date >= %s::date)
              AND (%s::date IS NULL OR t.end_date <= %s::date)
            ORDER BY t.start_date ASC, t.tournament_id ASC
            """,
            (
                game_id, game_id,
                status, status,
                start_date, start_date,
                end_date, end_date,
            ),
        )
        return cur.fetchall()


def get_tournament(
    conn: psycopg.Connection[Any],
    tournament_id: int,
) -> dict[str, Any]:
    """Return a single tournament or raise NotFoundError."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                t.tournament_id,
                t.name,
                t.description,
                t.game_id,
                g.name AS game_name,
                t.organizer_id,
                u.username AS organizer_username,
                t.status,
                t.start_date,
                t.end_date,
                t.max_teams,
                t.prize_pool,
                t.created_at
            FROM tournaments t
            JOIN games g ON g.game_id = t.game_id
            JOIN users u ON u.user_id = t.organizer_id
            WHERE t.tournament_id = %s
            """,
            (tournament_id,),
        )
        row = cur.fetchone()
    if row is None:
        raise NotFoundError(f"Tournament {tournament_id} does not exist.")
    return row


def list_eligible_tournaments(
    conn: psycopg.Connection[Any],
    team_id: int,
) -> list[dict[str, Any]]:
    """Return registration_open tournaments the team is eligible for but not yet registered."""
    with conn.cursor() as cur:
        # Verify team exists
        cur.execute("SELECT game_id, status FROM teams WHERE team_id = %s", (team_id,))
        team = cur.fetchone()
        if team is None:
            raise NotFoundError(f"Team {team_id} does not exist.")

        cur.execute(
            """
            SELECT
                t.tournament_id,
                t.name,
                t.game_id,
                g.name AS game_name,
                t.start_date,
                t.end_date,
                t.max_teams,
                t.prize_pool,
                (
                    SELECT COUNT(*) FROM registrations r2
                    WHERE r2.tournament_id = t.tournament_id AND r2.status = 'approved'
                ) AS approved_count
            FROM tournaments t
            JOIN games g ON g.game_id = t.game_id
            WHERE t.status = 'registration_open'
              AND t.game_id = %s
              AND NOT EXISTS (
                  SELECT 1 FROM registrations r
                  WHERE r.tournament_id = t.tournament_id
                    AND r.team_id = %s
              )
            ORDER BY t.start_date ASC
            """,
            (team["game_id"], team_id),
        )
        return cur.fetchall()


# ---------------------------------------------------------------------------
# Create
# ---------------------------------------------------------------------------

def create_tournament(
    conn: psycopg.Connection[Any],
    *,
    actor_user_id: int,
    game_id: int,
    name: str,
    description: str | None = None,
    start_date: str,
    end_date: str,
    max_teams: int,
    prize_pool: Decimal | float | int | str = 0,
) -> dict[str, Any]:
    """Create a new draft tournament + initial status history row (FR-002)."""
    name = name.strip() if name else ""
    if not name:
        raise ValidationError("Tournament name is required.")
    if len(name) > 120:
        raise ValidationError("Tournament name must be at most 120 characters.")
    if not start_date:
        raise ValidationError("start_date is required.")
    if not end_date:
        raise ValidationError("end_date is required.")
    if max_teams is None:
        raise ValidationError("max_teams is required.")
    try:
        max_teams = int(max_teams)
    except (TypeError, ValueError):
        raise ValidationError("max_teams must be an integer.")
    if max_teams < 2:
        raise ValidationError("max_teams must be at least 2.")

    try:
        prize_pool = Decimal(str(prize_pool))
    except Exception:
        raise ValidationError("prize_pool must be a valid decimal number.")
    if prize_pool < Decimal("0"):
        raise ValidationError("prize_pool cannot be negative.")

    try:
        s_date = _date.fromisoformat(str(start_date))
        e_date = _date.fromisoformat(str(end_date))
    except (ValueError, TypeError):
        raise ValidationError("start_date and end_date must be valid dates (YYYY-MM-DD).")
    if e_date < s_date:
        raise ValidationError("end_date cannot be before start_date.")

    with conn.transaction(), conn.cursor() as cur:
        ensure_game_exists(conn, game_id)
        cur.execute(
            """
            INSERT INTO tournaments
                (game_id, organizer_id, name, description,
                 start_date, end_date, max_teams, prize_pool)
            VALUES (%s, %s, %s, %s, %s::date, %s::date, %s, %s)
            RETURNING tournament_id, status
            """,
            (
                game_id,
                actor_user_id,
                name,
                description or None,
                start_date,
                end_date,
                max_teams,
                prize_pool,
            ),
        )
        row = cur.fetchone()
        tournament_id = row["tournament_id"]
        initial_status = row["status"]

        _record_status_change(
            cur,
            tournament_id=tournament_id,
            old_status=None,
            new_status=initial_status,
            changed_by=actor_user_id,
            note="Tournament created",
        )

    return get_tournament(conn, tournament_id)


# ---------------------------------------------------------------------------
# Update (draft only)
# ---------------------------------------------------------------------------

def update_tournament(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
    *,
    name: str | None = None,
    description: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    max_teams: int | None = None,
    prize_pool: Decimal | float | int | str | None = None,
) -> dict[str, Any]:
    """Update a draft tournament (FR-003). Only the assigned organizer in draft status."""
    with conn.transaction(), conn.cursor() as cur:
        t = _require_tournament(cur, tournament_id)
        _require_organizer(t, actor_user_id)

        if t["status"] != "draft":
            raise BusinessRuleError(
                f"Tournament can only be updated in 'draft' status "
                f"(current: '{t['status']}')."
            )

        # Build update dict with provided fields
        updates: dict[str, Any] = {}
        if name is not None:
            name = name.strip()
            if not name:
                raise ValidationError("Tournament name cannot be blank.")
            if len(name) > 120:
                raise ValidationError("Tournament name must be at most 120 characters.")
            updates["name"] = name
        if description is not None:
            updates["description"] = description or None
        if start_date is not None:
            updates["start_date"] = start_date
        if end_date is not None:
            updates["end_date"] = end_date
        if max_teams is not None:
            try:
                max_teams = int(max_teams)
            except (TypeError, ValueError):
                raise ValidationError("max_teams must be an integer.")
            if max_teams < 2:
                raise ValidationError("max_teams must be at least 2.")
            updates["max_teams"] = max_teams
        if prize_pool is not None:
            try:
                prize_pool = Decimal(str(prize_pool))
            except Exception:
                raise ValidationError("prize_pool must be a valid decimal number.")
            if prize_pool < Decimal("0"):
                raise ValidationError("prize_pool cannot be negative.")
            updates["prize_pool"] = prize_pool

        if not updates:
            return dict(t)

        # Validate effective date range (either field may come from the existing row)
        effective_start = updates.get("start_date", t["start_date"])
        effective_end = updates.get("end_date", t["end_date"])
        if effective_start is not None and effective_end is not None:
            try:
                s = _date.fromisoformat(str(effective_start))
                e = _date.fromisoformat(str(effective_end))
            except (ValueError, TypeError):
                raise ValidationError("start_date and end_date must be valid dates (YYYY-MM-DD).")
            if e < s:
                raise ValidationError("end_date cannot be before start_date.")

        set_clause = ", ".join(f"{col} = %s" for col in updates)
        values = list(updates.values()) + [tournament_id]
        cur.execute(
            f"UPDATE tournaments SET {set_clause} WHERE tournament_id = %s",
            values,
        )

    return get_tournament(conn, tournament_id)


# ---------------------------------------------------------------------------
# Status transitions
# ---------------------------------------------------------------------------

def open_registration(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """draft → registration_open."""
    with conn.transaction(), conn.cursor() as cur:
        t = _require_tournament(cur, tournament_id)
        _require_organizer(t, actor_user_id)
        if t["status"] != "draft":
            raise BusinessRuleError(
                f"Tournament must be in 'draft' status to open registration "
                f"(current: '{t['status']}')."
            )
        cur.execute(
            "UPDATE tournaments SET status = 'registration_open' WHERE tournament_id = %s",
            (tournament_id,),
        )
        _record_status_change(
            cur, tournament_id, t["status"], "registration_open", actor_user_id
        )
    return get_tournament(conn, tournament_id)


def close_registration(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """registration_open → registration_closed; precondition: no pending registrations."""
    with conn.transaction(), conn.cursor() as cur:
        t = _require_tournament(cur, tournament_id)
        _require_organizer(t, actor_user_id)
        if t["status"] != "registration_open":
            raise BusinessRuleError(
                f"Tournament must be in 'registration_open' status to close registration "
                f"(current: '{t['status']}')."
            )
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM registrations
            WHERE tournament_id = %s AND status = 'pending'
            """,
            (tournament_id,),
        )
        pending_count = cur.fetchone()["n"]
        if pending_count > 0:
            raise BusinessRuleError(
                f"Cannot close registration: {pending_count} pending registration(s) must be "
                "approved or rejected first."
            )
        cur.execute(
            "UPDATE tournaments SET status = 'registration_closed' WHERE tournament_id = %s",
            (tournament_id,),
        )
        _record_status_change(
            cur, tournament_id, t["status"], "registration_closed", actor_user_id
        )
    return get_tournament(conn, tournament_id)


def start_tournament(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """registration_closed → ongoing; precondition: ≥2 approved + fixture exists."""
    with conn.transaction(), conn.cursor() as cur:
        t = _require_tournament(cur, tournament_id)
        _require_organizer(t, actor_user_id)
        if t["status"] != "registration_closed":
            raise BusinessRuleError(
                f"Tournament must be in 'registration_closed' status to start "
                f"(current: '{t['status']}')."
            )
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM registrations
            WHERE tournament_id = %s AND status = 'approved'
            """,
            (tournament_id,),
        )
        approved_count = cur.fetchone()["n"]
        if approved_count < 2:
            raise BusinessRuleError(
                f"Tournament needs at least 2 approved teams to start "
                f"(currently approved: {approved_count})."
            )
        cur.execute(
            "SELECT COUNT(*) AS n FROM matches WHERE tournament_id = %s",
            (tournament_id,),
        )
        match_count = cur.fetchone()["n"]
        if match_count == 0:
            raise BusinessRuleError(
                "Tournament bracket has not been generated yet. "
                "Generate the bracket before starting the tournament."
            )
        cur.execute(
            "UPDATE tournaments SET status = 'ongoing' WHERE tournament_id = %s",
            (tournament_id,),
        )
        _record_status_change(
            cur, tournament_id, t["status"], "ongoing", actor_user_id
        )
    return get_tournament(conn, tournament_id)


def cancel_tournament(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """any non-finished/cancelled → cancelled."""
    with conn.transaction(), conn.cursor() as cur:
        t = _require_tournament(cur, tournament_id)
        _require_organizer(t, actor_user_id)
        if t["status"] in ("finished", "cancelled"):
            raise BusinessRuleError(
                f"Tournament cannot be cancelled from status '{t['status']}'."
            )
        cur.execute(
            "UPDATE tournaments SET status = 'cancelled' WHERE tournament_id = %s",
            (tournament_id,),
        )
        _record_status_change(
            cur, tournament_id, t["status"], "cancelled", actor_user_id
        )
    return get_tournament(conn, tournament_id)
