"""Tournament registration management (Flask-free domain logic).

Owner:  Muhammet Ahmet Saydam / Mehmet Raşit Arda
Tables: registrations, tournaments, teams, team_memberships, games
Spec:   docs/tournaments.md (FR-013..FR-021)

All functions accept a psycopg3 Connection with row_factory=dict_row and raise
DomainError subclasses; never import Flask here.
"""
from __future__ import annotations

from typing import Any

import psycopg

from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ValidationError,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _require_registration(cur, registration_id: int) -> dict[str, Any]:
    cur.execute(
        """
        SELECT registration_id, tournament_id, team_id, status, seed,
               registered_at, decided_by, decided_at
        FROM registrations
        WHERE registration_id = %s
        FOR UPDATE
        """,
        (registration_id,),
    )
    row = cur.fetchone()
    if row is None:
        raise NotFoundError(f"Registration {registration_id} does not exist.")
    return row


def _require_tournament_organizer(cur, tournament_id: int, actor_user_id: int) -> dict[str, Any]:
    """Lock and return the tournament row; raise AuthorizationError if actor is not organizer."""
    cur.execute(
        """
        SELECT tournament_id, organizer_id, status, max_teams, game_id
        FROM tournaments
        WHERE tournament_id = %s
        FOR UPDATE
        """,
        (tournament_id,),
    )
    t = cur.fetchone()
    if t is None:
        raise NotFoundError(f"Tournament {tournament_id} does not exist.")
    if t["organizer_id"] != actor_user_id:
        raise AuthorizationError("Only the assigned organizer can perform this action.")
    return t


def _get_team_captain(cur, team_id: int) -> int | None:
    cur.execute(
        """
        SELECT u.user_id
        FROM team_memberships tm
        JOIN users u ON u.user_id = tm.user_id
        WHERE tm.team_id = %s
          AND tm.role = 'captain'
          AND tm.left_at IS NULL
        LIMIT 1
        """,
        (team_id,),
    )
    row = cur.fetchone()
    return row["user_id"] if row else None


# ---------------------------------------------------------------------------
# List registrations for a tournament
# ---------------------------------------------------------------------------

def list_registrations(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
) -> list[dict[str, Any]]:
    """Return all registrations for a tournament (organizer only)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT organizer_id FROM tournaments WHERE tournament_id = %s",
            (tournament_id,),
        )
        t = cur.fetchone()
        if t is None:
            raise NotFoundError(f"Tournament {tournament_id} does not exist.")
        if t["organizer_id"] != actor_user_id:
            raise AuthorizationError("Only the assigned organizer can view registrations.")

        cur.execute(
            """
            SELECT
                r.registration_id,
                r.tournament_id,
                r.team_id,
                tm.name AS team_name,
                tm.tag  AS team_tag,
                r.status,
                r.seed,
                r.registered_at,
                r.decided_by,
                r.decided_at,
                (
                    SELECT COUNT(*) FROM team_memberships mem
                    WHERE mem.team_id = r.team_id AND mem.left_at IS NULL
                ) AS roster_size
            FROM registrations r
            JOIN teams tm ON tm.team_id = r.team_id
            WHERE r.tournament_id = %s
            ORDER BY r.registered_at ASC
            """,
            (tournament_id,),
        )
        return cur.fetchall()


# ---------------------------------------------------------------------------
# Register a team
# ---------------------------------------------------------------------------

def register_team(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    team_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Submit a registration for a team (captain only). Returns the new registration row."""
    with conn.transaction(), conn.cursor() as cur:
        # Fetch and lock tournament (FOR UPDATE to prevent concurrent over-registration)
        cur.execute(
            """
            SELECT tournament_id, status, max_teams, game_id
            FROM tournaments
            WHERE tournament_id = %s
            FOR UPDATE
            """,
            (tournament_id,),
        )
        t = cur.fetchone()
        if t is None:
            raise NotFoundError(f"Tournament {tournament_id} does not exist.")
        if t["status"] != "registration_open":
            raise BusinessRuleError(
                f"Tournament is not open for registration (status: '{t['status']}')."
            )

        # Fetch team
        cur.execute(
            "SELECT team_id, game_id, status FROM teams WHERE team_id = %s",
            (team_id,),
        )
        team = cur.fetchone()
        if team is None:
            raise NotFoundError(f"Team {team_id} does not exist.")
        if team["status"] != "active":
            raise BusinessRuleError("Only active teams can register for tournaments.")
        if team["game_id"] != t["game_id"]:
            raise BusinessRuleError(
                "Team's game does not match the tournament's game."
            )

        # Verify actor is captain
        captain_id = _get_team_captain(cur, team_id)
        if captain_id != actor_user_id:
            raise AuthorizationError("Only the team captain can register the team.")

        # Check full roster (team_size from games)
        cur.execute("SELECT team_size FROM games WHERE game_id = %s", (t["game_id"],))
        game = cur.fetchone()
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM team_memberships
            WHERE team_id = %s AND left_at IS NULL
            """,
            (team_id,),
        )
        roster_count = cur.fetchone()["n"]
        if roster_count != game["team_size"]:
            raise BusinessRuleError(
                f"Team must have exactly {game['team_size']} active members "
                f"(currently {roster_count})."
            )

        # Check capacity
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM registrations
            WHERE tournament_id = %s AND status = 'approved'
            """,
            (tournament_id,),
        )
        approved_count = cur.fetchone()["n"]
        if approved_count >= t["max_teams"]:
            raise BusinessRuleError("Tournament has reached its maximum team capacity.")

        # Check duplicate registration
        cur.execute(
            """
            SELECT registration_id FROM registrations
            WHERE tournament_id = %s AND team_id = %s
            """,
            (tournament_id, team_id),
        )
        existing = cur.fetchone()
        if existing is not None:
            raise ConflictError(
                f"Team {team_id} is already registered for tournament {tournament_id}."
            )

        cur.execute(
            """
            INSERT INTO registrations (tournament_id, team_id, status)
            VALUES (%s, %s, 'pending')
            RETURNING registration_id, tournament_id, team_id, status, registered_at
            """,
            (tournament_id, team_id),
        )
        return cur.fetchone()


# ---------------------------------------------------------------------------
# Withdraw registration
# ---------------------------------------------------------------------------

def withdraw_registration(
    conn: psycopg.Connection[Any],
    registration_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Withdraw a pending registration (captain of registered team only)."""
    with conn.transaction(), conn.cursor() as cur:
        reg = _require_registration(cur, registration_id)
        if reg["status"] != "pending":
            raise BusinessRuleError(
                f"Only pending registrations can be withdrawn "
                f"(current status: '{reg['status']}')."
            )
        # Verify actor is captain of the team
        captain_id = _get_team_captain(cur, reg["team_id"])
        if captain_id != actor_user_id:
            raise AuthorizationError(
                "Only the team captain can withdraw the registration."
            )

        cur.execute(
            """
            UPDATE registrations
            SET status = 'withdrawn', decided_by = %s, decided_at = now()
            WHERE registration_id = %s
            RETURNING registration_id, tournament_id, team_id, status
            """,
            (actor_user_id, registration_id),
        )
        return cur.fetchone()


# ---------------------------------------------------------------------------
# Approve registration (TOCTOU-safe)
# ---------------------------------------------------------------------------

def approve_registration(
    conn: psycopg.Connection[Any],
    registration_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Approve a pending registration with capacity re-check (TOCTOU-safe)."""
    with conn.transaction(), conn.cursor() as cur:
        reg = _require_registration(cur, registration_id)
        if reg["status"] != "pending":
            raise BusinessRuleError(
                f"Only pending registrations can be approved "
                f"(current status: '{reg['status']}')."
            )

        # Lock tournament row for capacity check
        t = _require_tournament_organizer(cur, reg["tournament_id"], actor_user_id)
        if t["status"] != "registration_open":
            raise BusinessRuleError(
                f"Tournament is not in registration_open status "
                f"(current: '{t['status']}')."
            )

        # Re-validate team is still active, same game, and has a full roster (FR-008)
        cur.execute(
            "SELECT game_id, status FROM teams WHERE team_id = %s",
            (reg["team_id"],),
        )
        team = cur.fetchone()
        if team is None:
            raise NotFoundError(f"Team {reg['team_id']} no longer exists.")
        if team["status"] != "active":
            raise BusinessRuleError(
                "Team is no longer active and cannot be approved."
            )
        if team["game_id"] != t["game_id"]:
            raise BusinessRuleError(
                "Team's game no longer matches the tournament's game."
            )

        cur.execute("SELECT team_size FROM games WHERE game_id = %s", (t["game_id"],))
        game = cur.fetchone()
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM team_memberships
            WHERE team_id = %s AND left_at IS NULL
            """,
            (reg["team_id"],),
        )
        roster_count = cur.fetchone()["n"]
        if roster_count != game["team_size"]:
            raise BusinessRuleError(
                f"Team must have exactly {game['team_size']} active members "
                f"(currently {roster_count}). Cannot approve."
            )

        # Re-check capacity (TOCTOU)
        cur.execute(
            """
            SELECT COUNT(*) AS n FROM registrations
            WHERE tournament_id = %s AND status = 'approved'
            """,
            (reg["tournament_id"],),
        )
        approved_count = cur.fetchone()["n"]
        if approved_count >= t["max_teams"]:
            raise BusinessRuleError(
                "Tournament has reached its maximum team capacity. Cannot approve."
            )

        cur.execute(
            """
            UPDATE registrations
            SET status = 'approved', decided_by = %s, decided_at = now()
            WHERE registration_id = %s
            RETURNING registration_id, tournament_id, team_id, status
            """,
            (actor_user_id, registration_id),
        )
        return cur.fetchone()


# ---------------------------------------------------------------------------
# Reject registration
# ---------------------------------------------------------------------------

def reject_registration(
    conn: psycopg.Connection[Any],
    registration_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Reject a pending registration (organizer only)."""
    with conn.transaction(), conn.cursor() as cur:
        reg = _require_registration(cur, registration_id)
        if reg["status"] != "pending":
            raise BusinessRuleError(
                f"Only pending registrations can be rejected "
                f"(current status: '{reg['status']}')."
            )

        # Verify organizer and tournament status
        cur.execute(
            "SELECT organizer_id, status FROM tournaments WHERE tournament_id = %s",
            (reg["tournament_id"],),
        )
        t = cur.fetchone()
        if t["organizer_id"] != actor_user_id:
            raise AuthorizationError("Only the assigned organizer can reject registrations.")
        if t["status"] != "registration_open":
            raise BusinessRuleError(
                f"Registrations can only be rejected while tournament is in "
                f"'registration_open' status (current: '{t['status']}')."
            )

        cur.execute(
            """
            UPDATE registrations
            SET status = 'rejected', decided_by = %s, decided_at = now()
            WHERE registration_id = %s
            RETURNING registration_id, tournament_id, team_id, status
            """,
            (actor_user_id, registration_id),
        )
        return cur.fetchone()


# ---------------------------------------------------------------------------
# Update seed
# ---------------------------------------------------------------------------

def update_seed(
    conn: psycopg.Connection[Any],
    registration_id: int,
    actor_user_id: int,
    seed: int | None,
) -> dict[str, Any]:
    """Set or clear the seed for an approved registration (organizer only).

    Allowed when tournament is registration_open or registration_closed.
    Seed must be in [1, max_teams] and unique within the tournament (or null).
    """
    with conn.transaction(), conn.cursor() as cur:
        reg = _require_registration(cur, registration_id)
        if reg["status"] != "approved":
            raise BusinessRuleError(
                f"Only approved registrations can have a seed assigned "
                f"(current status: '{reg['status']}')."
            )

        # Fetch and lock tournament
        t = _require_tournament_organizer(cur, reg["tournament_id"], actor_user_id)
        if t["status"] not in ("registration_open", "registration_closed"):
            raise BusinessRuleError(
                f"Seeds can only be assigned when tournament is 'registration_open' or "
                f"'registration_closed' (current: '{t['status']}')."
            )

        if seed is not None:
            try:
                seed = int(seed)
            except (TypeError, ValueError):
                raise ValidationError("seed must be an integer.")
            if seed < 1 or seed > t["max_teams"]:
                raise ValidationError(
                    f"seed must be between 1 and {t['max_teams']} (got {seed})."
                )
            # Uniqueness check (excluding the current registration)
            cur.execute(
                """
                SELECT registration_id FROM registrations
                WHERE tournament_id = %s AND seed = %s AND registration_id <> %s
                """,
                (reg["tournament_id"], seed, registration_id),
            )
            if cur.fetchone() is not None:
                raise ConflictError(
                    f"Seed {seed} is already assigned to another team in this tournament."
                )

        cur.execute(
            """
            UPDATE registrations
            SET seed = %s
            WHERE registration_id = %s
            RETURNING registration_id, tournament_id, team_id, status, seed
            """,
            (seed, registration_id),
        )
        return cur.fetchone()
