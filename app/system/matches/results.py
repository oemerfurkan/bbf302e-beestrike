"""Match result entry and captain result reports (Flask-free domain logic).

Owner:  Muhammet Ahmet Saydam
Tables: matches, result_reports (captain lookup delegated to app.system.teams,
        tournament lookup delegated to app.system.tournaments)
Spec:   docs/matches.md (BS-003, BS-005, BS-007..BS-011, FR-004..FR-009)

All functions accept a psycopg3 Connection with row_factory=dict_row and raise
DomainError subclasses; never import Flask here.
"""

from __future__ import annotations

from typing import Any

import psycopg

from app.system import teams as teams_system
from app.system import tournaments as tournaments_system
from app.system.core.errors import (
    AuthorizationError,
    BusinessRuleError,
    ConflictError,
    NotFoundError,
    ValidationError,
)

from .bracket import _advance_winner
from .types import MatchReportRow, NeedsReviewMatchRow

# ---------------------------------------------------------------------------
# Internal validation helpers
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


def _validate_bo_scores(
    t1s: int,
    t2s: int,
    winner_id: int,
    team1_id: int,
    team2_id: int,
    best_of: int,
) -> None:
    """Raise ValidationError if scores violate BS-003 or BS-011."""
    if t1s < 0 or t2s < 0:
        raise ValidationError("Match scores cannot be negative.")
    if t1s == t2s:
        raise ValidationError("Draws are not allowed.")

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


# ---------------------------------------------------------------------------
# FR-004 / FR-009 — Organizer enters or corrects a match result
# ---------------------------------------------------------------------------


def enter_result(
    conn: psycopg.Connection[Any],
    match_id: int,
    actor_user_id: int,
    *,
    team1_score: Any,
    team2_score: Any,
    winner_team_id: Any,
) -> dict[str, Any]:
    """Enter or correct an official match result (FR-004 / FR-009, organizer* only)."""
    t1s = _parse_strict_int(team1_score, "team1_score")
    t2s = _parse_strict_int(team2_score, "team2_score")
    win_id = _parse_strict_int(winner_team_id, "winner_team_id")

    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT m.match_id, m.tournament_id, m.status,
                   m.next_match_id, m.next_slot,
                   m.team1_id, m.team2_id, m.winner_team_id, m.best_of,
                   t.organizer_id, t.status AS tournament_status
            FROM matches m
            JOIN tournaments t ON t.tournament_id = m.tournament_id
            WHERE m.match_id = %s
            FOR UPDATE OF m, t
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
        if win_id not in (match["team1_id"], match["team2_id"]):
            raise ValidationError(
                "winner_team_id must be one of the two teams in this match."
            )

        _validate_bo_scores(
            t1s,
            t2s,
            win_id,
            match["team1_id"],
            match["team2_id"],
            match["best_of"],
        )

        is_correction = match["status"] == "completed"
        winner_changed = is_correction and match["winner_team_id"] != win_id

        # Lock next match if present so correction/advancement cannot race with next-match play (BS-010)
        if match["next_match_id"]:
            cur.execute(
                """
                SELECT match_id, status,
                       (scheduled_at IS NOT NULL AND scheduled_at <= now()) AS has_started_time
                FROM matches
                WHERE match_id = %s
                FOR UPDATE
                """,
                (match["next_match_id"],),
            )
            nxt = cur.fetchone()
            if is_correction and nxt is not None:
                if nxt["status"] == "completed" or nxt["has_started_time"]:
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
            (t1s, t2s, win_id, actor_user_id, match_id),
        )

        if match["next_match_id"] and (not is_correction or winner_changed):
            _advance_winner(cur, match["next_match_id"], match["next_slot"], win_id)

        # Close any pending reports for this match (BS-009)
        cur.execute(
            """
            UPDATE result_reports
            SET status = 'closed', reviewed_at = now(), reviewed_by = %s
            WHERE match_id = %s AND status = 'pending'
            """,
            (actor_user_id, match_id),
        )

        # FR-009: if a correction changed the winner, close stale pending reports on the next match
        if winner_changed and match["next_match_id"]:
            cur.execute(
                """
                UPDATE result_reports
                SET status = 'closed', reviewed_at = now(), reviewed_by = %s
                WHERE match_id = %s AND status = 'pending'
                """,
                (actor_user_id, match["next_match_id"]),
            )

    return {"match_id": match_id, "winner_team_id": win_id}


# ---------------------------------------------------------------------------
# FR-006 — Captain submits a result report
# ---------------------------------------------------------------------------


def submit_report(
    conn: psycopg.Connection[Any],
    match_id: int,
    actor_user_id: int,
    *,
    reporting_team_id: Any,
    team1_score: Any,
    team2_score: Any,
    winner_team_id: Any,
) -> dict[str, Any]:
    """Submit a captain result report (FR-006, captain of one of the two teams)."""
    rep_team_id = _parse_strict_int(reporting_team_id, "reporting_team_id")
    t1s = _parse_strict_int(team1_score, "team1_score")
    t2s = _parse_strict_int(team2_score, "team2_score")
    win_id = _parse_strict_int(winner_team_id, "winner_team_id")

    try:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT m.match_id, m.tournament_id, m.status,
                           m.team1_id, m.team2_id, m.best_of,
                           t.status AS tournament_status
                    FROM matches m
                    JOIN tournaments t ON t.tournament_id = m.tournament_id
                    WHERE m.match_id = %s
                    FOR UPDATE OF m, t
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
                if rep_team_id not in (match["team1_id"], match["team2_id"]):
                    raise ValidationError(
                        "reporting_team_id must be one of the two teams in this match."
                    )
                if win_id not in (match["team1_id"], match["team2_id"]):
                    raise ValidationError(
                        "winner_team_id must be one of the two teams in this match."
                    )

            # Verify team is active and actor is its captain
            roster = teams_system.get_team_roster_snapshot(conn, rep_team_id)
            if roster["status"] != "active":
                raise BusinessRuleError(
                    "Only active teams can submit result reports."
                )
            if roster["captain_id"] != actor_user_id:
                raise AuthorizationError(
                    "Only the captain of the reporting team can submit a report."
                )

            _validate_bo_scores(
                t1s,
                t2s,
                win_id,
                match["team1_id"],
                match["team2_id"],
                match["best_of"],
            )

            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT report_id FROM result_reports
                    WHERE match_id = %s AND reporting_team_id = %s AND status = 'pending'
                    """,
                    (match_id, rep_team_id),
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
                    (match_id, actor_user_id, rep_team_id, t1s, t2s, win_id),
                )
                return cur.fetchone()
    except psycopg.errors.UniqueViolation as exc:
        raise ConflictError(
            "Your team has already submitted a pending report for this match. "
            "Wait for the organizer to review it, or ask them to reject it first."
        ) from exc


# ---------------------------------------------------------------------------
# FR-007 — List reports for a match & review queue
# ---------------------------------------------------------------------------


def list_reports(
    conn: psycopg.Connection[Any],
    match_id: int,
    actor_user_id: int,
) -> list[MatchReportRow]:
    """Return all reports for a match (FR-007, organizer* only)."""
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
            raise AuthorizationError("Only the assigned organizer can view reports.")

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
                rr.reviewed_by,
                rr.reviewed_at
            FROM result_reports rr
            JOIN users u  ON u.user_id  = rr.reported_by
            JOIN teams rt ON rt.team_id = rr.reporting_team_id
            JOIN teams wt ON wt.team_id = rr.winner_team_id
            WHERE rr.match_id = %s
            ORDER BY rr.created_at ASC, rr.report_id ASC
            """,
            (match_id,),
        )
        return list(cur.fetchall())


def get_captain_pending_match_ids(
    conn: psycopg.Connection[Any],
    tournament_id: int,
    team_id: int,
) -> set[int]:
    """Return match IDs in *tournament_id* where *team_id* has a pending result report."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT rr.match_id
            FROM result_reports rr
            JOIN matches m ON m.match_id = rr.match_id
            WHERE m.tournament_id = %s
              AND rr.reporting_team_id = %s
              AND rr.status = 'pending'
            """,
            (tournament_id, team_id),
        )
        return {r["match_id"] for r in cur.fetchall()}


def get_matches_needing_review(
    conn: psycopg.Connection[Any],
    actor_user_id: int,
    tournament_id: int | None = None,
) -> list[NeedsReviewMatchRow]:
    """Return incomplete ongoing matches with pending reports (FR-007).

    If ``tournament_id`` is provided, verifies the tournament exists and belongs
    to ``actor_user_id``.
    """
    if tournament_id is not None:
        t = tournaments_system.get_tournament(conn, tournament_id)
        if t["organizer_id"] != actor_user_id:
            raise AuthorizationError(
                "Only the assigned organizer can review reports for this tournament."
            )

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
              AND tour.status = 'ongoing'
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
        return list(cur.fetchall())


# ---------------------------------------------------------------------------
# FR-008 — Confirm / reject a report
# ---------------------------------------------------------------------------


def confirm_report(
    conn: psycopg.Connection[Any],
    report_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Confirm a pending report as the official result (FR-008, BS-010)."""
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
            FOR UPDATE OF rr, m, t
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
        # Defensive guards before score validation (prevents CheckViolation 500)
        if rr["match_status"] not in ("pending", "scheduled"):
            raise BusinessRuleError(
                f"Match is not in a reportable state (current: '{rr['match_status']}')."
            )
        if not rr["team1_id"] or not rr["team2_id"]:
            raise BusinessRuleError(
                "Both teams must be assigned before confirming a report."
            )
        if rr["winner_team_id"] not in (rr["team1_id"], rr["team2_id"]):
            raise ValidationError(
                "winner_team_id in report must be one of the two teams in this match."
            )

        # Re-validate scores against current best_of (BS-003, BS-011)
        _validate_bo_scores(
            rr["team1_score"],
            rr["team2_score"],
            rr["winner_team_id"],
            rr["team1_id"],
            rr["team2_id"],
            rr["best_of"],
        )

        # Lock next match if advancing (BS-010)
        if rr["next_match_id"]:
            cur.execute(
                "SELECT match_id FROM matches WHERE match_id = %s FOR UPDATE",
                (rr["next_match_id"],),
            )

        cur.execute(
            """
            UPDATE result_reports
            SET status = 'confirmed', reviewed_by = %s, reviewed_at = now()
            WHERE report_id = %s
            """,
            (actor_user_id, report_id),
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
                rr["team1_score"],
                rr["team2_score"],
                rr["winner_team_id"],
                actor_user_id,
                rr["match_id"],
            ),
        )

        if rr["next_match_id"]:
            _advance_winner(
                cur, rr["next_match_id"], rr["next_slot"], rr["winner_team_id"]
            )

        cur.execute(
            """
            UPDATE result_reports
            SET status = 'closed', reviewed_by = %s, reviewed_at = now()
            WHERE match_id = %s AND status = 'pending' AND report_id <> %s
            """,
            (actor_user_id, rr["match_id"], report_id),
        )

    return {
        "report_id": report_id,
        "match_id": rr["match_id"],
        "winner_team_id": rr["winner_team_id"],
    }


def reject_report(
    conn: psycopg.Connection[Any],
    report_id: int,
    actor_user_id: int,
) -> dict[str, Any]:
    """Reject a pending report (FR-008, organizer* only)."""
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            SELECT rr.report_id, rr.match_id, rr.status,
                   t.organizer_id, t.status AS tournament_status
            FROM result_reports rr
            JOIN matches m ON m.match_id = rr.match_id
            JOIN tournaments t ON t.tournament_id = m.tournament_id
            WHERE rr.report_id = %s
            FOR UPDATE OF rr, m, t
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
