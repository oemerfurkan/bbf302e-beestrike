"""Match result entry and captain result reports (Flask-free domain logic).

Owner:  Muhammet Ahmet Saydam
Tables: matches, result_reports, tournaments, team_memberships
Spec:   docs/matches.md (FR-004, FR-006, FR-007, FR-008, FR-009)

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
# Internal helpers
# ---------------------------------------------------------------------------

def _advance_winner(cur, next_match_id: int, next_slot: int, winner_id: int) -> None:
    """Place winner into the correct team slot of the next match."""
    if next_slot == 1:
        cur.execute(
            "UPDATE matches SET team1_id = %s WHERE match_id = %s",
            (winner_id, next_match_id),
        )
    else:
        cur.execute(
            "UPDATE matches SET team2_id = %s WHERE match_id = %s",
            (winner_id, next_match_id),
        )


def _validate_bo_scores(
    t1s: int,
    t2s: int,
    winner_id: int,
    team1_id: int,
    team2_id: int,
    best_of: int,
) -> None:
    """Raise ValidationError if the scores are invalid for the given best_of."""
    wins_needed = (best_of + 1) // 2
    winner_score = t1s if winner_id == team1_id else t2s
    loser_score = t2s if winner_id == team1_id else t1s

    if winner_score != wins_needed:
        raise ValidationError(
            f"In a Bo{best_of} the winner needs exactly {wins_needed} wins "
            f"(submitted: {winner_score})."
        )
    if loser_score >= wins_needed:
        raise ValidationError(
            f"Loser score ({loser_score}) cannot reach or exceed "
            f"{wins_needed} in a Bo{best_of}."
        )


def _get_team_captain(cur, team_id: int) -> int | None:
    cur.execute(
        """
        SELECT user_id FROM team_memberships
        WHERE team_id = %s AND role = 'captain' AND left_at IS NULL
        LIMIT 1
        """,
        (team_id,),
    )
    row = cur.fetchone()
    return row["user_id"] if row else None


# ---------------------------------------------------------------------------
# FR-004 / FR-009 — Organizer enters or corrects a match result
# ---------------------------------------------------------------------------

def enter_result(
    conn: psycopg.Connection[Any],
    match_id: int,
    actor_user_id: int,
    *,
    team1_score: int,
    team2_score: int,
    winner_team_id: int,
) -> dict[str, Any]:
    """Enter or correct a match result (organizer* only).

    FR-004: direct entry; FR-009: correction (next match must not have started).
    Advances the winner and closes pending reports.
    """
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT m.match_id, m.tournament_id, m.status,
                   m.next_match_id, m.next_slot,
                   m.team1_id, m.team2_id, m.best_of,
                   t.organizer_id, t.status AS tournament_status
            FROM matches m
            JOIN tournaments t ON t.tournament_id = m.tournament_id
            WHERE m.match_id = %s
            FOR UPDATE OF m
            """,
            (match_id,),
        )
        match = cur.fetchone()
        if match is None:
            raise NotFoundError(f"Match {match_id} does not exist.")
        if match["organizer_id"] != actor_user_id:
            raise AuthorizationError(
                "Only the assigned organizer can enter or correct a match result."
            )
        if match["tournament_status"] != "ongoing":
            raise BusinessRuleError(
                f"Results can only be entered for ongoing tournaments "
                f"(current: '{match['tournament_status']}')."
            )
        if match["status"] == "bye":
            raise BusinessRuleError("Cannot set a result on a bye match.")
        if not match["team1_id"] or not match["team2_id"]:
            raise BusinessRuleError(
                "Both teams must be assigned before entering a result."
            )
        if winner_team_id not in (match["team1_id"], match["team2_id"]):
            raise ValidationError("winner_team_id must be one of the two teams in this match.")

        _validate_bo_scores(
            team1_score, team2_score, winner_team_id,
            match["team1_id"], match["team2_id"],
            match["best_of"],
        )

        # FR-009: correction — ensure next match has not started
        if match["status"] == "completed" and match["next_match_id"]:
            cur.execute(
                """
                SELECT 1 FROM matches
                WHERE match_id = %s
                  AND (status = 'completed'
                       OR (scheduled_at IS NOT NULL AND scheduled_at <= now()))
                """,
                (match["next_match_id"],),
            )
            if cur.fetchone():
                raise BusinessRuleError(
                    "Cannot correct result: the next match has already started."
                )

        cur.execute(
            """
            UPDATE matches
            SET team1_score       = %s,
                team2_score       = %s,
                winner_team_id    = %s,
                status            = 'completed',
                result_entered_by = %s,
                completed_at      = now()
            WHERE match_id = %s
            """,
            (
                team1_score, team2_score, winner_team_id,
                actor_user_id, match_id,
            ),
        )

        if match["next_match_id"]:
            _advance_winner(
                cur, match["next_match_id"], match["next_slot"], winner_team_id
            )

        # Close any pending reports for this match
        cur.execute(
            """
            UPDATE result_reports
            SET status = 'closed', reviewed_at = now(), reviewed_by = %s
            WHERE match_id = %s AND status = 'pending'
            """,
            (actor_user_id, match_id),
        )

        # FR-009: when correcting a result, also close pending reports on the next match
        # (the participant slot was just rewritten; old reports reference stale context)
        if match["status"] == "completed" and match["next_match_id"]:
            cur.execute(
                """
                UPDATE result_reports
                SET status = 'closed', reviewed_at = now(), reviewed_by = %s
                WHERE match_id = %s AND status = 'pending'
                """,
                (actor_user_id, match["next_match_id"]),
            )

    return {"match_id": match_id, "winner_team_id": winner_team_id}


# ---------------------------------------------------------------------------
# FR-006 — Captain submits a result report
# ---------------------------------------------------------------------------

def submit_report(
    conn: psycopg.Connection[Any],
    match_id: int,
    actor_user_id: int,
    *,
    reporting_team_id: int,
    team1_score: int,
    team2_score: int,
    winner_team_id: int,
) -> dict[str, Any]:
    """Submit a captain result report (FR-006)."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT m.match_id, m.tournament_id, m.status,
                   m.team1_id, m.team2_id, m.best_of,
                   t.status AS tournament_status
            FROM matches m
            JOIN tournaments t ON t.tournament_id = m.tournament_id
            WHERE m.match_id = %s
            FOR UPDATE OF m
            """,
            (match_id,),
        )
        match = cur.fetchone()
        if match is None:
            raise NotFoundError(f"Match {match_id} does not exist.")
        if match["tournament_status"] != "ongoing":
            raise BusinessRuleError(
                f"Reports can only be submitted for ongoing tournaments "
                f"(current: '{match['tournament_status']}')."
            )
        if match["status"] not in ("pending", "scheduled"):
            raise BusinessRuleError(
                f"Match is not in a reportable state (current: '{match['status']}')."
            )
        if not match["team1_id"] or not match["team2_id"]:
            raise BusinessRuleError(
                "Both teams must be assigned before submitting a report."
            )
        if reporting_team_id not in (match["team1_id"], match["team2_id"]):
            raise ValidationError(
                "reporting_team_id must be one of the two teams in this match."
            )
        if winner_team_id not in (match["team1_id"], match["team2_id"]):
            raise ValidationError("winner_team_id must be one of the two teams in this match.")

        # Verify actor is captain of reporting_team
        captain_id = _get_team_captain(cur, reporting_team_id)
        if captain_id != actor_user_id:
            raise AuthorizationError(
                "Only the captain of the reporting team can submit a report."
            )

        _validate_bo_scores(
            team1_score, team2_score, winner_team_id,
            match["team1_id"], match["team2_id"],
            match["best_of"],
        )

        # Check for existing pending report from same team
        cur.execute(
            """
            SELECT report_id FROM result_reports
            WHERE match_id = %s AND reporting_team_id = %s AND status = 'pending'
            """,
            (match_id, reporting_team_id),
        )
        if cur.fetchone() is not None:
            raise ConflictError(
                "Your team has already submitted a pending report for this match. "
                "Wait for the organizer to review it, or ask them to reject it first."
            )

        cur.execute(
            """
            INSERT INTO result_reports
                (match_id, reported_by, reporting_team_id,
                 team1_score, team2_score, winner_team_id)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING report_id, match_id, reporting_team_id, status, created_at
            """,
            (
                match_id, actor_user_id, reporting_team_id,
                team1_score, team2_score, winner_team_id,
            ),
        )
        return cur.fetchone()


# ---------------------------------------------------------------------------
# FR-008 — List reports for a match
# ---------------------------------------------------------------------------

def list_reports(
    conn: psycopg.Connection[Any],
    match_id: int,
    actor_user_id: int,
) -> list[dict[str, Any]]:
    """Return all reports for a match (organizer* only)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT t.organizer_id
            FROM matches m
            JOIN tournaments t ON t.tournament_id = m.tournament_id
            WHERE m.match_id = %s
            """,
            (match_id,),
        )
        row = cur.fetchone()
        if row is None:
            raise NotFoundError(f"Match {match_id} does not exist.")
        if row["organizer_id"] != actor_user_id:
            raise AuthorizationError(
                "Only the assigned organizer can view reports."
            )

        cur.execute(
            """
            SELECT
                rr.report_id,
                rr.match_id,
                rr.status,
                rr.reported_by,
                u.username  AS reported_by_username,
                rr.reporting_team_id,
                rt.name     AS reporting_team_name,
                rr.team1_score,
                rr.team2_score,
                rr.winner_team_id,
                wt.name     AS winner_team_name,
                rr.created_at,
                rr.reviewed_at
            FROM result_reports rr
            JOIN users u  ON u.user_id  = rr.reported_by
            JOIN teams rt ON rt.team_id = rr.reporting_team_id
            JOIN teams wt ON wt.team_id = rr.winner_team_id
            WHERE rr.match_id = %s
            ORDER BY rr.created_at ASC
            """,
            (match_id,),
        )
        return cur.fetchall()


def get_matches_needing_review(
    conn: psycopg.Connection[Any],
    actor_user_id: int,
    tournament_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return incomplete matches with pending reports, optionally filtered by tournament.

    If tournament_id is provided, only matches from tournaments where this user
    is the organizer are returned.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT
                m.match_id,
                m.tournament_id,
                tour.name                             AS tournament_name,
                m.round_no,
                m.match_no,
                m.best_of,
                t1.name                               AS team1_name,
                t2.name                               AS team2_name,
                COUNT(rr.report_id)                   AS pending_reports,
                COUNT(DISTINCT rr.winner_team_id) > 1 AS conflict
            FROM matches m
            JOIN tournaments tour ON tour.tournament_id = m.tournament_id
            LEFT JOIN teams t1 ON t1.team_id = m.team1_id
            LEFT JOIN teams t2 ON t2.team_id = m.team2_id
            JOIN result_reports rr
                ON rr.match_id = m.match_id AND rr.status = 'pending'
            WHERE m.status NOT IN ('completed', 'bye')
              AND tour.organizer_id = %s
              AND (%s::integer IS NULL OR m.tournament_id = %s::integer)
            GROUP BY m.match_id, m.tournament_id, tour.name,
                     m.round_no, m.match_no, m.best_of,
                     t1.name, t2.name
            HAVING COUNT(rr.report_id) > 0
            ORDER BY conflict DESC, m.tournament_id, m.round_no, m.match_no
            """,
            (actor_user_id, tournament_id, tournament_id),
        )
        return cur.fetchall()


# ---------------------------------------------------------------------------
# FR-008 — Confirm / reject a report
# ---------------------------------------------------------------------------

def confirm_report(
    conn: psycopg.Connection[Any],
    report_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Confirm a pending report as the official result (FR-008).

    Marks report confirmed, sets match to completed, advances winner,
    closes other pending reports for this match.
    """
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT rr.report_id, rr.match_id, rr.status,
                   rr.team1_score, rr.team2_score, rr.winner_team_id,
                   rr.reporting_team_id,
                   m.tournament_id, m.status AS match_status,
                   m.team1_id, m.team2_id, m.best_of,
                   m.next_match_id, m.next_slot,
                   t.organizer_id, t.status AS tournament_status
            FROM result_reports rr
            JOIN matches m ON m.match_id = rr.match_id
            JOIN tournaments t ON t.tournament_id = m.tournament_id
            WHERE rr.report_id = %s
            FOR UPDATE OF rr, m
            """,
            (report_id,),
        )
        rr = cur.fetchone()
        if rr is None:
            raise NotFoundError(f"Report {report_id} does not exist.")
        if rr["organizer_id"] != actor_user_id:
            raise AuthorizationError("Only the assigned organizer can confirm reports.")
        if rr["tournament_status"] != "ongoing":
            raise BusinessRuleError(
                f"Reports can only be confirmed for ongoing tournaments "
                f"(current: '{rr['tournament_status']}')."
            )
        if rr["status"] != "pending":
            raise BusinessRuleError(
                f"Only pending reports can be confirmed (current: '{rr['status']}')."
            )
        if rr["match_status"] == "completed":
            raise BusinessRuleError("Match is already completed.")

        # Re-validate scores against current best_of (match might have been reformatted)
        _validate_bo_scores(
            rr["team1_score"], rr["team2_score"], rr["winner_team_id"],
            rr["team1_id"], rr["team2_id"],
            rr["best_of"],
        )

        # Confirm the report
        cur.execute(
            """
            UPDATE result_reports
            SET status = 'confirmed', reviewed_by = %s, reviewed_at = now()
            WHERE report_id = %s
            """,
            (actor_user_id, report_id),
        )

        # Set match to completed
        cur.execute(
            """
            UPDATE matches
            SET team1_score    = %s,
                team2_score    = %s,
                winner_team_id = %s,
                status         = 'completed',
                result_entered_by = %s,
                completed_at   = now()
            WHERE match_id = %s
            """,
            (
                rr["team1_score"], rr["team2_score"], rr["winner_team_id"],
                actor_user_id, rr["match_id"],
            ),
        )

        # Advance winner
        if rr["next_match_id"]:
            _advance_winner(
                cur, rr["next_match_id"], rr["next_slot"], rr["winner_team_id"]
            )

        # Close other pending reports for this match
        cur.execute(
            """
            UPDATE result_reports
            SET status = 'closed', reviewed_by = %s, reviewed_at = now()
            WHERE match_id = %s AND status = 'pending' AND report_id <> %s
            """,
            (actor_user_id, rr["match_id"], report_id),
        )

    return {"report_id": report_id, "match_id": rr["match_id"], "winner_team_id": rr["winner_team_id"]}


def reject_report(
    conn: psycopg.Connection[Any],
    report_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Reject a pending report (organizer* only)."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT rr.report_id, rr.match_id, rr.status,
                   t.organizer_id, t.status AS tournament_status
            FROM result_reports rr
            JOIN matches m ON m.match_id = rr.match_id
            JOIN tournaments t ON t.tournament_id = m.tournament_id
            WHERE rr.report_id = %s
            FOR UPDATE OF rr
            """,
            (report_id,),
        )
        rr = cur.fetchone()
        if rr is None:
            raise NotFoundError(f"Report {report_id} does not exist.")
        if rr["organizer_id"] != actor_user_id:
            raise AuthorizationError("Only the assigned organizer can reject reports.")
        if rr["tournament_status"] != "ongoing":
            raise BusinessRuleError(
                f"Reports can only be rejected for ongoing tournaments "
                f"(current: '{rr['tournament_status']}')."
            )
        if rr["status"] != "pending":
            raise BusinessRuleError(
                f"Only pending reports can be rejected (current: '{rr['status']}')."
            )

        cur.execute(
            """
            UPDATE result_reports
            SET status = 'rejected', reviewed_by = %s, reviewed_at = now()
            WHERE report_id = %s
            RETURNING report_id, match_id, status
            """,
            (actor_user_id, report_id),
        )
        return cur.fetchone()
