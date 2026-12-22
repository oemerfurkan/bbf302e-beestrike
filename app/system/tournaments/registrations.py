"""Tournament registration management and seeding (Flask-free domain logic).

Owner:  Mehmet Raşit Arda
Tables: registrations (team/captain/roster checks delegated to app.system.teams)
Spec:   docs/tournaments.md (BS-006..BS-011, FR-006..FR-010, FR-012)

All functions accept a psycopg3 Connection with row_factory=dict_row and raise
DomainError subclasses; never import Flask here.
"""

from __future__ import annotations

from typing import Any

import psycopg

from app.system import teams as teams_system
from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ValidationError,
)

from .types import RegistrationCounts, TournamentRegistrationsOverview

# ---------------------------------------------------------------------------
# Internal helpers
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


def _require_registration(
    cur: psycopg.Cursor[Any], registration_id: int
) -> dict[str, Any]:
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


def _require_tournament_organizer(
    cur: psycopg.Cursor[Any],
    tournament_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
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


# ---------------------------------------------------------------------------
# Cross-module read/write helpers
# ---------------------------------------------------------------------------


def get_team_registration(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    team_id: int,
) -> dict[str, Any] | None:
    """Return the registration row for ``(tournament_id, team_id)``, or None."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT registration_id, tournament_id, team_id, status, seed,
                   registered_at, decided_by, decided_at
            FROM registrations
            WHERE tournament_id = %s AND team_id = %s
            """,
            (tournament_id, team_id),
        )
        return cur.fetchone()


def get_approved_registrations(
    conn: psycopg.Connection[Any],
    tournament_id: int,
) -> list[dict[str, Any]]:
    """Return approved team_ids and seeds for ``tournament_id``, ordered by seed ASC NULLS LAST."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT team_id, seed
            FROM registrations
            WHERE tournament_id = %s AND status = 'approved'
            ORDER BY seed ASC NULLS LAST, registered_at ASC
            """,
            (tournament_id,),
        )
        return list(cur.fetchall())


def withdraw_team_prestart_registrations(
    conn: psycopg.Connection[Any],
    team_id: int,
) -> int:
    """Withdraw a disbanded team's pending/approved registrations in pre-start tournaments (FR-012).

    Runs inside the caller's transaction (called by Users FR-015 on solo-captain
    account deactivation). Clears ``seed`` per BS-009 and preserves any existing
    organizer decision audit trail (``decided_by`` / ``decided_at``) per BS-010.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            UPDATE registrations r
            SET status = 'withdrawn',
                seed = NULL
            FROM tournaments t
            WHERE r.tournament_id = t.tournament_id
              AND r.team_id = %s
              AND r.status IN ('pending', 'approved')
              AND t.status IN ('draft', 'registration_open', 'registration_closed')
            """,
            (team_id,),
        )
        return cur.rowcount


# ---------------------------------------------------------------------------
# FR-010 — List registrations + status counts + remaining slots
# ---------------------------------------------------------------------------


def list_registrations(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    actor_user_id: int,
) -> TournamentRegistrationsOverview:
    """Return all registrations, per-status counts, and remaining slots (FR-010, organizer*)."""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT organizer_id, max_teams FROM tournaments WHERE tournament_id = %s",
            (tournament_id,),
        )
        t = cur.fetchone()
        if t is None:
            raise NotFoundError(f"Tournament {tournament_id} does not exist.")
        if t["organizer_id"] != actor_user_id:
            raise AuthorizationError(
                "Only the assigned organizer can view registrations."
            )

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
            ORDER BY r.registered_at ASC, r.registration_id ASC
            """,
            (tournament_id,),
        )
        rows = list(cur.fetchall())

    counts: RegistrationCounts = {
        "pending": 0,
        "approved": 0,
        "rejected": 0,
        "withdrawn": 0,
        "total": len(rows),
    }
    for row in rows:
        st = row["status"]
        if st in counts:
            counts[st] += 1  # type: ignore[literal-required]

    max_teams = int(t["max_teams"])
    remaining_slots = max(0, max_teams - counts["approved"])

    return {
        "tournament_id": tournament_id,
        "max_teams": max_teams,
        "remaining_slots": remaining_slots,
        "counts": counts,
        "registrations": rows,
    }


# ---------------------------------------------------------------------------
# FR-006 — Register a team (captain only)
# ---------------------------------------------------------------------------


def register_team(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    team_id: Any,
    actor_user_id: int,
) -> dict[str, Any]:
    """Submit a registration for a team (FR-006, captain only)."""
    parsed_team_id = _parse_strict_int(team_id, "team_id")

    try:
        with conn.transaction():
            with conn.cursor() as cur:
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

            # Delegate team existence, captaincy, status, game, and roster check to teams module
            team = teams_system.get_team_roster_snapshot(
                conn, parsed_team_id, for_update=True
            )
            if team["captain_id"] != actor_user_id:
                raise AuthorizationError("Only the team captain can register the team.")
            if team["status"] != "active":
                raise BusinessRuleError(
                    "Only active teams can register for tournaments."
                )
            if team["game_id"] != t["game_id"]:
                raise BusinessRuleError(
                    "Team's game does not match the tournament's game."
                )
            if team["active_roster_size"] != team["required_team_size"]:
                raise BusinessRuleError(
                    f"Team must have exactly {team['required_team_size']} active members "
                    f"(currently {team['active_roster_size']})."
                )

            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT COUNT(*) AS n FROM registrations
                    WHERE tournament_id = %s AND status = 'approved'
                    """,
                    (tournament_id,),
                )
                approved_count = int(cur.fetchone()["n"])
                if approved_count >= t["max_teams"]:
                    raise BusinessRuleError(
                        "Tournament has reached its maximum team capacity."
                    )

                cur.execute(
                    """
                    SELECT registration_id FROM registrations
                    WHERE tournament_id = %s AND team_id = %s
                    """,
                    (tournament_id, parsed_team_id),
                )
                if cur.fetchone() is not None:
                    raise ConflictError(
                        f"Team {parsed_team_id} is already registered for tournament {tournament_id}."
                    )

                cur.execute(
                    """
                    INSERT INTO registrations (tournament_id, team_id, status)
                    VALUES (%s, %s, 'pending')
                    RETURNING registration_id, tournament_id, team_id, status, registered_at
                    """,
                    (tournament_id, parsed_team_id),
                )
                return cur.fetchone()
    except psycopg.errors.UniqueViolation as exc:
        raise ConflictError(
            f"Team {parsed_team_id} is already registered for tournament {tournament_id}."
        ) from exc


# ---------------------------------------------------------------------------
# FR-007 — Withdraw a pending registration (captain only, BS-010: decided_* NULL)
# ---------------------------------------------------------------------------


def withdraw_registration(
    conn: psycopg.Connection[Any],
    registration_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Withdraw a pending registration (FR-007, captain only).

    Per BS-010, captain withdrawal does NOT populate ``decided_by`` or ``decided_at``
    (those fields are strictly for organizer approve/reject decisions).
    """
    with conn.transaction():
        with conn.cursor() as cur:
            reg = _require_registration(cur, registration_id)
            cur.execute(
                """
                SELECT tournament_id, status
                FROM tournaments
                WHERE tournament_id = %s
                FOR UPDATE
                """,
                (reg["tournament_id"],),
            )
            t = cur.fetchone()
            if t is None:
                raise NotFoundError(
                    f"Tournament {reg['tournament_id']} does not exist."
                )
            if t["status"] != "registration_open":
                raise BusinessRuleError(
                    f"Registrations can only be withdrawn while registration is open "
                    f"(tournament status: '{t['status']}')."
                )

        team = teams_system.get_team_roster_snapshot(
            conn, reg["team_id"], for_update=True
        )
        if team["captain_id"] != actor_user_id:
            raise AuthorizationError(
                "Only the team captain can withdraw the registration."
            )
        if team["status"] != "active":
            raise BusinessRuleError(
                "Only an active team's captain can withdraw a registration."
            )
        if reg["status"] != "pending":
            raise BusinessRuleError(
                f"Only pending registrations can be withdrawn "
                f"(current status: '{reg['status']}')."
            )

        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE registrations
                SET status = 'withdrawn'
                WHERE registration_id = %s
                RETURNING registration_id, tournament_id, team_id, status,
                          decided_by, decided_at
                """,
                (registration_id,),
            )
            return cur.fetchone()


# ---------------------------------------------------------------------------
# FR-008 — Approve registration (TOCTOU-safe, BS-011)
# ---------------------------------------------------------------------------


def approve_registration(
    conn: psycopg.Connection[Any],
    registration_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Approve a pending registration with atomic capacity & roster re-check (FR-008, BS-011)."""
    with conn.transaction():
        with conn.cursor() as cur:
            reg = _require_registration(cur, registration_id)
            t = _require_tournament_organizer(cur, reg["tournament_id"], actor_user_id)

            if reg["status"] != "pending":
                raise BusinessRuleError(
                    f"Only pending registrations can be approved "
                    f"(current status: '{reg['status']}')."
                )
            if t["status"] != "registration_open":
                raise BusinessRuleError(
                    f"Tournament is not in registration_open status "
                    f"(current: '{t['status']}')."
                )

        # Re-validate team is still active, same game, and has full roster via teams module
        team = teams_system.get_team_roster_snapshot(
            conn, reg["team_id"], for_update=True
        )
        if team["status"] != "active":
            raise BusinessRuleError("Team is no longer active and cannot be approved.")
        if team["game_id"] != t["game_id"]:
            raise BusinessRuleError(
                "Team's game no longer matches the tournament's game."
            )
        if team["active_roster_size"] != team["required_team_size"]:
            raise BusinessRuleError(
                f"Team must have exactly {team['required_team_size']} active members "
                f"(currently {team['active_roster_size']}). Cannot approve."
            )

        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*) AS n FROM registrations
                WHERE tournament_id = %s AND status = 'approved'
                """,
                (reg["tournament_id"],),
            )
            approved_count = int(cur.fetchone()["n"])
            if approved_count >= t["max_teams"]:
                raise BusinessRuleError(
                    "Tournament has reached its maximum team capacity. Cannot approve."
                )

            cur.execute(
                """
                UPDATE registrations
                SET status = 'approved', decided_by = %s, decided_at = now()
                WHERE registration_id = %s
                RETURNING registration_id, tournament_id, team_id, status,
                          decided_by, decided_at
                """,
                (actor_user_id, registration_id),
            )
            return cur.fetchone()


# ---------------------------------------------------------------------------
# FR-008 — Reject registration
# ---------------------------------------------------------------------------


def reject_registration(
    conn: psycopg.Connection[Any],
    registration_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Reject a pending registration (FR-008, organizer* only)."""
    with conn.transaction(), conn.cursor() as cur:
        reg = _require_registration(cur, registration_id)
        t = _require_tournament_organizer(cur, reg["tournament_id"], actor_user_id)

        if reg["status"] != "pending":
            raise BusinessRuleError(
                f"Only pending registrations can be rejected "
                f"(current status: '{reg['status']}')."
            )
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
            RETURNING registration_id, tournament_id, team_id, status,
                      decided_by, decided_at
            """,
            (actor_user_id, registration_id),
        )
        return cur.fetchone()


# ---------------------------------------------------------------------------
# FR-009 — Update seed (BS-009)
# ---------------------------------------------------------------------------


def update_seed(
    conn: psycopg.Connection[Any],
    registration_id: int,
    actor_user_id: int,
    seed: int | None,
) -> dict[str, Any]:
    """Set or clear the seed for an approved registration (FR-009, organizer* only)."""
    try:
        with conn.transaction(), conn.cursor() as cur:
            reg = _require_registration(cur, registration_id)
            t = _require_tournament_organizer(cur, reg["tournament_id"], actor_user_id)

            if reg["status"] != "approved":
                raise BusinessRuleError(
                    f"Only approved registrations can have a seed assigned "
                    f"(current status: '{reg['status']}')."
                )
            if t["status"] not in ("registration_open", "registration_closed"):
                raise BusinessRuleError(
                    f"Seeds can only be assigned when tournament is 'registration_open' or "
                    f"'registration_closed' (current: '{t['status']}')."
                )

            parsed_seed: int | None = None
            if seed is not None:
                parsed_seed = _parse_strict_int(seed, "seed")
                if parsed_seed < 1 or parsed_seed > t["max_teams"]:
                    raise ValidationError(
                        f"seed must be between 1 and {t['max_teams']} (got {parsed_seed})."
                    )
                cur.execute(
                    """
                    SELECT registration_id FROM registrations
                    WHERE tournament_id = %s AND seed = %s AND registration_id <> %s
                    """,
                    (reg["tournament_id"], parsed_seed, registration_id),
                )
                if cur.fetchone() is not None:
                    raise ConflictError(
                        f"Seed {parsed_seed} is already assigned to another team in this tournament."
                    )

            cur.execute(
                """
                UPDATE registrations
                SET seed = %s
                WHERE registration_id = %s
                RETURNING registration_id, tournament_id, team_id, status, seed
                """,
                (parsed_seed, registration_id),
            )
            return cur.fetchone()
    except psycopg.errors.UniqueViolation as exc:
        raise ConflictError(
            f"Seed {seed} is already assigned to another team in this tournament."
        ) from exc
