"""Tournament CRUD and status transitions (Flask-free domain logic).

Owner:  Mehmet Raşit Arda
Tables: tournaments (status history delegated to app.system.stats,
        team lookups delegated to app.system.teams,
        bracket readiness delegated to app.system.matches)
Spec:   docs/tournaments.md (BS-001..BS-005, FR-001..FR-005, FR-011)

All functions accept a psycopg3 Connection with row_factory=dict_row and raise
DomainError subclasses; never import Flask here.
"""

from __future__ import annotations

from datetime import date as _date
from decimal import Decimal, InvalidOperation
from typing import Any

import psycopg

from app.system import stats as stats_system
from app.system import teams as teams_system
from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    NotFoundError,
    ValidationError,
)
from app.system.core.guards import ensure_game_exists

from .registrations import get_approved_registrations
from .types import EligibleTournamentRow, TournamentRow

_VALID_STATUSES = (
    "draft",
    "registration_open",
    "registration_closed",
    "ongoing",
    "finished",
    "cancelled",
)
_MAX_NAME_LENGTH = 120
_MAX_DESCRIPTION_LENGTH = 1000
_MAX_TEAMS_LIMIT = 32767
_MAX_PRIZE_POOL = Decimal("9999999999.99")
_UNSET: Any = object()


# ---------------------------------------------------------------------------
# Validation & locking helpers
# ---------------------------------------------------------------------------


def _parse_strict_int(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or value is None:
        raise ValidationError(f"{field_name} must be an integer.")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return int(value.strip())
        except ValueError as exc:
            raise ValidationError(f"{field_name} must be an integer.") from exc
    raise ValidationError(f"{field_name} must be an integer.")


def _parse_iso_date(value: Any, field_name: str) -> _date:
    if isinstance(value, _date) and not hasattr(value, "hour"):
        return value
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field_name} must be a valid date (YYYY-MM-DD).")
    try:
        return _date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ValidationError(
            f"{field_name} must be a valid date (YYYY-MM-DD)."
        ) from exc


def _validate_name(name: Any) -> str:
    if not isinstance(name, str):
        raise ValidationError("Tournament name is required.")
    cleaned = name.strip()
    if not cleaned:
        raise ValidationError("Tournament name is required.")
    if len(cleaned) > _MAX_NAME_LENGTH:
        raise ValidationError(
            f"Tournament name must be at most {_MAX_NAME_LENGTH} characters."
        )
    return cleaned


def _validate_description(description: Any) -> str | None:
    if description is None:
        return None
    if not isinstance(description, str):
        raise ValidationError("Tournament description must be a string.")
    cleaned = description.strip()
    if not cleaned:
        return None
    if len(cleaned) > _MAX_DESCRIPTION_LENGTH:
        raise ValidationError(
            f"Tournament description must be at most {_MAX_DESCRIPTION_LENGTH} characters."
        )
    return cleaned


def _validate_prize_pool(prize_pool: Any) -> Decimal:
    if isinstance(prize_pool, bool) or prize_pool is None:
        raise ValidationError("prize_pool must be a valid non-negative decimal number.")
    try:
        dec = Decimal(str(prize_pool))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValidationError(
            "prize_pool must be a valid non-negative decimal number."
        ) from exc
    if not dec.is_finite() or dec < Decimal("0"):
        raise ValidationError("prize_pool cannot be negative.")
    if dec > _MAX_PRIZE_POOL:
        raise ValidationError(f"prize_pool cannot exceed {_MAX_PRIZE_POOL}.")
    return dec


def get_tournament_for_update(
    conn: psycopg.Connection[Any],
    tournament_id: int,
) -> dict[str, Any]:
    """Lock and return the raw tournament row inside an active transaction."""
    with conn.cursor() as cur:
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
        raise AuthorizationError("Only the assigned organizer can perform this action.")


# ---------------------------------------------------------------------------
# Read operations (FR-001, FR-011)
# ---------------------------------------------------------------------------


def list_tournaments(
    conn: psycopg.Connection[Any],
    *,
    game_id: int | None = None,
    status: str | None = None,
    start_date: str | _date | None = None,
    end_date: str | _date | None = None,
) -> list[TournamentRow]:
    """Return tournaments matching the given filters (FR-001)."""
    clean_status: str | None = None
    if status is not None and str(status).strip():
        clean_status = str(status).strip()
        if clean_status not in _VALID_STATUSES:
            raise ValidationError(
                f"Invalid status filter '{clean_status}'. "
                f"Must be one of: {', '.join(_VALID_STATUSES)}."
            )

    parsed_start = _parse_iso_date(start_date, "start_date") if start_date else None
    parsed_end = _parse_iso_date(end_date, "end_date") if end_date else None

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
                game_id,
                game_id,
                clean_status,
                clean_status,
                parsed_start,
                parsed_start,
                parsed_end,
                parsed_end,
            ),
        )
        return list(cur.fetchall())


def get_tournament(
    conn: psycopg.Connection[Any],
    tournament_id: int,
) -> TournamentRow:
    """Return a single tournament or raise NotFoundError (FR-001)."""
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
    actor_user_id: int,
) -> list[EligibleTournamentRow]:
    """Return registration_open tournaments the captain's team can register for (FR-011).

    Verifies that ``actor_user_id`` is the captain of an active team. If the team
    does not currently have a full roster for its game, returns an empty list because
    it is not eligible for any tournament yet. Excludes full tournaments and
    tournaments where the team already has a registration.
    """
    team = teams_system.get_team_roster_snapshot(conn, team_id)
    if team["captain_id"] != actor_user_id:
        raise AuthorizationError(
            "Only the team captain can view eligible tournaments for this team."
        )
    if team["status"] != "active":
        raise BusinessRuleError("Only active teams can register for tournaments.")

    if team["active_roster_size"] != team["required_team_size"]:
        return []

    with conn.cursor() as cur:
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
                COALESCE(app_cnt.approved_count, 0) AS approved_count,
                (t.max_teams - COALESCE(app_cnt.approved_count, 0)) AS remaining_slots
            FROM tournaments t
            JOIN games g ON g.game_id = t.game_id
            LEFT JOIN (
                SELECT tournament_id, COUNT(*) AS approved_count
                FROM registrations
                WHERE status = 'approved'
                GROUP BY tournament_id
            ) app_cnt ON app_cnt.tournament_id = t.tournament_id
            WHERE t.status = 'registration_open'
              AND t.game_id = %s
              AND COALESCE(app_cnt.approved_count, 0) < t.max_teams
              AND NOT EXISTS (
                  SELECT 1 FROM registrations r
                  WHERE r.tournament_id = t.tournament_id
                    AND r.team_id = %s
              )
            ORDER BY t.start_date ASC, t.tournament_id ASC
            """,
            (team["game_id"], team_id),
        )
        return list(cur.fetchall())


# ---------------------------------------------------------------------------
# Create (FR-002)
# ---------------------------------------------------------------------------


def create_tournament(
    conn: psycopg.Connection[Any],
    *,
    actor_user_id: int,
    game_id: Any,
    name: str,
    description: str | None = None,
    start_date: str | _date,
    end_date: str | _date,
    max_teams: Any,
    prize_pool: Decimal | float | int | str = 0,
) -> TournamentRow:
    """Create a new draft tournament + initial status history row (FR-002)."""
    parsed_game_id = _parse_strict_int(game_id, "game_id")
    cleaned_name = _validate_name(name)
    cleaned_desc = _validate_description(description)
    s_date = _parse_iso_date(start_date, "start_date")
    e_date = _parse_iso_date(end_date, "end_date")
    if e_date < s_date:
        raise ValidationError("end_date cannot be before start_date.")

    parsed_max_teams = _parse_strict_int(max_teams, "max_teams")
    if parsed_max_teams < 2 or parsed_max_teams > _MAX_TEAMS_LIMIT:
        raise ValidationError(f"max_teams must be between 2 and {_MAX_TEAMS_LIMIT}.")

    parsed_prize = _validate_prize_pool(prize_pool)

    with conn.transaction():
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_id, is_active
                FROM users
                WHERE user_id = %s
                FOR SHARE
                """,
                (actor_user_id,),
            )
            actor_row = cur.fetchone()
            if actor_row is None:
                raise NotFoundError(f"User {actor_user_id} does not exist.")
            if not actor_row["is_active"]:
                raise AuthorizationError("Inactive users cannot create tournaments.")

            cur.execute(
                """
                SELECT 1
                FROM user_roles ur
                JOIN roles r ON r.role_id = ur.role_id
                WHERE ur.user_id = %s AND r.role_name = 'organizer'
                FOR SHARE
                """,
                (actor_user_id,),
            )
            if cur.fetchone() is None:
                raise AuthorizationError(
                    "Only active organizers can create tournaments."
                )

        ensure_game_exists(conn, parsed_game_id)
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO tournaments
                    (game_id, organizer_id, name, description,
                     start_date, end_date, max_teams, prize_pool)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING tournament_id, status
                """,
                (
                    parsed_game_id,
                    actor_user_id,
                    cleaned_name,
                    cleaned_desc,
                    s_date,
                    e_date,
                    parsed_max_teams,
                    parsed_prize,
                ),
            )
            row = cur.fetchone()
            tournament_id = int(row["tournament_id"])
            initial_status = row["status"]

        stats_system.record_status_change(
            conn,
            tournament_id=tournament_id,
            old_status=None,
            new_status=initial_status,
            changed_by=actor_user_id,
            note="Tournament created",
        )

    return get_tournament(conn, tournament_id)


# ---------------------------------------------------------------------------
# Update — draft only (FR-003)
# ---------------------------------------------------------------------------


def update_tournament(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
    *,
    game_id: Any = _UNSET,
    name: Any = _UNSET,
    description: Any = _UNSET,
    start_date: Any = _UNSET,
    end_date: Any = _UNSET,
    max_teams: Any = _UNSET,
    prize_pool: Any = _UNSET,
) -> TournamentRow:
    """Update a draft tournament (FR-003). Only the assigned organizer in draft status."""
    with conn.transaction():
        t = get_tournament_for_update(conn, tournament_id)
        _require_organizer(t, actor_user_id)

        if t["status"] != "draft":
            raise BusinessRuleError(
                f"Tournament can only be updated in 'draft' status "
                f"(current: '{t['status']}')."
            )

        eff_game_id = t["game_id"]
        if game_id is not _UNSET and game_id is not None:
            eff_game_id = _parse_strict_int(game_id, "game_id")
            ensure_game_exists(conn, eff_game_id)

        eff_name = t["name"]
        if name is not _UNSET and name is not None:
            eff_name = _validate_name(name)

        eff_desc = t["description"]
        if description is not _UNSET:
            eff_desc = _validate_description(description)

        eff_start = t["start_date"]
        if start_date is not _UNSET and start_date is not None:
            eff_start = _parse_iso_date(start_date, "start_date")

        eff_end = t["end_date"]
        if end_date is not _UNSET and end_date is not None:
            eff_end = _parse_iso_date(end_date, "end_date")

        if eff_end < eff_start:
            raise ValidationError("end_date cannot be before start_date.")

        eff_max_teams = t["max_teams"]
        if max_teams is not _UNSET and max_teams is not None:
            eff_max_teams = _parse_strict_int(max_teams, "max_teams")
            if eff_max_teams < 2 or eff_max_teams > _MAX_TEAMS_LIMIT:
                raise ValidationError(
                    f"max_teams must be between 2 and {_MAX_TEAMS_LIMIT}."
                )

        eff_prize = t["prize_pool"]
        if prize_pool is not _UNSET and prize_pool is not None:
            eff_prize = _validate_prize_pool(prize_pool)

        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE tournaments
                SET game_id     = %s,
                    name        = %s,
                    description = %s,
                    start_date  = %s,
                    end_date    = %s,
                    max_teams   = %s,
                    prize_pool  = %s
                WHERE tournament_id = %s
                """,
                (
                    eff_game_id,
                    eff_name,
                    eff_desc,
                    eff_start,
                    eff_end,
                    eff_max_teams,
                    eff_prize,
                    tournament_id,
                ),
            )

    return get_tournament(conn, tournament_id)


# ---------------------------------------------------------------------------
# Status transitions (FR-004, FR-005)
# ---------------------------------------------------------------------------


def open_registration(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
    *,
    note: str | None = None,
) -> TournamentRow:
    """draft -> registration_open (FR-004)."""
    with conn.transaction():
        t = get_tournament_for_update(conn, tournament_id)
        _require_organizer(t, actor_user_id)
        if t["status"] != "draft":
            raise BusinessRuleError(
                f"Tournament must be in 'draft' status to open registration "
                f"(current: '{t['status']}')."
            )
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE tournaments SET status = 'registration_open' WHERE tournament_id = %s",
                (tournament_id,),
            )
        stats_system.record_status_change(
            conn,
            tournament_id=tournament_id,
            old_status=t["status"],
            new_status="registration_open",
            changed_by=actor_user_id,
            note=note,
        )
    return get_tournament(conn, tournament_id)


def close_registration(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
    *,
    note: str | None = None,
) -> TournamentRow:
    """registration_open -> registration_closed; precondition: no pending registrations (FR-004)."""
    with conn.transaction():
        t = get_tournament_for_update(conn, tournament_id)
        _require_organizer(t, actor_user_id)
        if t["status"] != "registration_open":
            raise BusinessRuleError(
                f"Tournament must be in 'registration_open' status to close registration "
                f"(current: '{t['status']}')."
            )
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*) AS n FROM registrations
                WHERE tournament_id = %s AND status = 'pending'
                """,
                (tournament_id,),
            )
            pending_count = int(cur.fetchone()["n"])
            if pending_count > 0:
                raise BusinessRuleError(
                    f"Cannot close registration: {pending_count} pending registration(s) must be "
                    "approved or rejected first."
                )
            cur.execute(
                "UPDATE tournaments SET status = 'registration_closed' WHERE tournament_id = %s",
                (tournament_id,),
            )
        stats_system.record_status_change(
            conn,
            tournament_id=tournament_id,
            old_status=t["status"],
            new_status="registration_closed",
            changed_by=actor_user_id,
            note=note,
        )
    return get_tournament(conn, tournament_id)


def start_tournament(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
    *,
    note: str | None = None,
) -> TournamentRow:
    """registration_closed -> ongoing; requires >= 2 approved teams and up-to-date bracket (FR-004)."""
    from app.system.matches.bracket import verify_bracket_ready_for_start

    with conn.transaction():
        t = get_tournament_for_update(conn, tournament_id)
        _require_organizer(t, actor_user_id)
        if t["status"] != "registration_closed":
            raise BusinessRuleError(
                f"Tournament must be in 'registration_closed' status to start "
                f"(current: '{t['status']}')."
            )

        approved = get_approved_registrations(conn, tournament_id)
        if len(approved) < 2:
            raise BusinessRuleError(
                f"Tournament needs at least 2 approved teams to start "
                f"(currently approved: {len(approved)})."
            )

        # Lock approved teams in deterministic team_id order (FOR SHARE) so a
        # concurrent deactivate_user()/disband_team() cannot disband a team
        # mid-transition into 'ongoing'.
        approved_team_ids = sorted(int(r["team_id"]) for r in approved)
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT team_id, status
                FROM teams
                WHERE team_id = ANY(%s)
                ORDER BY team_id ASC
                FOR SHARE
                """,
                (approved_team_ids,),
            )
            team_rows = cur.fetchall()
        inactive_teams = [r["team_id"] for r in team_rows if r["status"] != "active"]
        if inactive_teams or len(team_rows) != len(approved_team_ids):
            raise BusinessRuleError(
                "All approved teams must remain active before starting the tournament."
            )

        # Verify the bracket exists and matches current approved teams & seed assignments
        verify_bracket_ready_for_start(conn, tournament_id, approved)

        with conn.cursor() as cur:
            cur.execute(
                "UPDATE tournaments SET status = 'ongoing' WHERE tournament_id = %s",
                (tournament_id,),
            )
        stats_system.record_status_change(
            conn,
            tournament_id=tournament_id,
            old_status=t["status"],
            new_status="ongoing",
            changed_by=actor_user_id,
            note=note,
        )
    return get_tournament(conn, tournament_id)


def cancel_tournament(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
    *,
    note: str | None = None,
) -> TournamentRow:
    """Cancel a tournament from any non-terminal status (FR-005)."""
    with conn.transaction():
        t = get_tournament_for_update(conn, tournament_id)
        _require_organizer(t, actor_user_id)
        if t["status"] in ("finished", "cancelled"):
            raise BusinessRuleError(
                f"Tournament cannot be cancelled from status '{t['status']}'."
            )
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE tournaments SET status = 'cancelled' WHERE tournament_id = %s",
                (tournament_id,),
            )
        stats_system.record_status_change(
            conn,
            tournament_id=tournament_id,
            old_status=t["status"],
            new_status="cancelled",
            changed_by=actor_user_id,
            note=note,
        )
    return get_tournament(conn, tournament_id)
