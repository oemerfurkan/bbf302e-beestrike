"""Matches and brackets.

Owner:  Muhammet Ahmet Saydam
Tables: matches, result_reports
Requirements: FR-22 to FR-28
Queries: Q-08 (team path to final), Q-09 (conflicting reports)

All queries are raw, parameterised SQL through app.db (no ORM).
"""
import math

import psycopg.errors
from flask import jsonify, request

from app import db

from . import bp


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _advance_winner(cur, next_match_id, next_slot, winner_id):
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


def _validate_bo_scores(t1s, t2s, winner_id, team1_id, team2_id, best_of):
    """Return an error string if the scores are invalid for the given best_of, else None."""
    wins_needed = (best_of + 1) // 2
    winner_score = t1s if winner_id == team1_id else t2s
    loser_score  = t2s if winner_id == team1_id else t1s

    if winner_score != wins_needed:
        return (
            f"In a Bo{best_of} the winner needs exactly {wins_needed} wins "
            f"(submitted: {winner_score})"
        )
    if loser_score >= wins_needed:
        return (
            f"Loser score ({loser_score}) cannot reach or exceed "
            f"{wins_needed} in a Bo{best_of}"
        )
    return None


# ---------------------------------------------------------------------------
# FR-26  –  View bracket
# GET /matches/<tournament_id>
# ---------------------------------------------------------------------------

@bp.route("/<int:tournament_id>", methods=["GET"])
def bracket(tournament_id):
    rows = db.query_all("""
        SELECT
            m.match_id,
            m.round_no,
            m.match_no,
            m.best_of,
            t1.name   AS team1_name,
            t2.name   AS team2_name,
            m.team1_score,
            m.team2_score,
            tw.name   AS winner_name,
            m.status,
            m.scheduled_at,
            m.completed_at
        FROM matches m
        LEFT JOIN teams t1 ON t1.team_id = m.team1_id
        LEFT JOIN teams t2 ON t2.team_id = m.team2_id
        LEFT JOIN teams tw ON tw.team_id = m.winner_team_id
        WHERE m.tournament_id = %s
        ORDER BY m.round_no, m.match_no
    """, (tournament_id,))

    return jsonify([dict(r) for r in rows])


# ---------------------------------------------------------------------------
# FR-22  –  Generate (or regenerate) bracket
# POST /matches/<tournament_id>/generate
# Body JSON: { "organizer_id": int, "best_of": 1|3|5 }
# ---------------------------------------------------------------------------

def _build_bracket(cur, tournament_id, org_id, best_of=1):
    """Insert match rows for a single-elimination bracket. Called inside a transaction."""
    # Tournament must be in a state where bracket generation makes sense.
    cur.execute(
        "SELECT status FROM tournaments WHERE tournament_id = %s", (tournament_id,)
    )
    t = cur.fetchone()
    if not t:
        raise ValueError("tournament not found")
    if t["status"] not in ("registration_closed", "ongoing"):
        raise ValueError(
            f"bracket can only be generated for a tournament in "
            f"'registration_closed' or 'ongoing' status (current: '{t['status']}')"
        )

    cur.execute("""
        SELECT 1 FROM matches
        WHERE tournament_id = %s
          AND (status = 'completed'
               OR (scheduled_at IS NOT NULL AND scheduled_at <= now()))
        LIMIT 1
    """, (tournament_id,))
    if cur.fetchone():
        raise ValueError("bracket cannot be regenerated after a match has started")

    cur.execute("DELETE FROM matches WHERE tournament_id = %s", (tournament_id,))

    cur.execute("""
        SELECT team_id FROM registrations
        WHERE tournament_id = %s AND status = 'approved'
        ORDER BY seed NULLS LAST, registered_at
    """, (tournament_id,))
    team_ids = [r["team_id"] for r in cur.fetchall()]
    n = len(team_ids)
    if n < 2:
        raise ValueError("need at least 2 approved teams")

    rounds = math.ceil(math.log2(n))
    bracket_size = 2 ** rounds
    while len(team_ids) < bracket_size:
        team_ids.append(None)

    match_map = {}
    for r in range(rounds, 0, -1):
        n_matches = 2 ** (rounds - r)
        for m in range(1, n_matches + 1):
            if r < rounds:
                next_match_no = math.ceil(m / 2)
                next_slot = 1 if m % 2 == 1 else 2
                next_match_id = match_map[(r + 1, next_match_no)]
            else:
                next_match_id = None
                next_slot = None

            cur.execute("""
                INSERT INTO matches
                    (tournament_id, round_no, match_no, status,
                     next_match_id, next_slot, best_of)
                VALUES (%s, %s, %s, 'pending', %s, %s, %s)
                RETURNING match_id
            """, (tournament_id, r, m, next_match_id, next_slot, best_of))
            match_map[(r, m)] = cur.fetchone()["match_id"]

    for m in range(1, bracket_size // 2 + 1):
        team1 = team_ids[m - 1]
        team2 = team_ids[bracket_size - m]
        match_id = match_map[(1, m)]

        if team2 is None:
            cur.execute("""
                UPDATE matches SET team1_id = %s, winner_team_id = %s, status = 'bye'
                WHERE match_id = %s
            """, (team1, team1, match_id))
            cur.execute(
                "SELECT next_match_id, next_slot FROM matches WHERE match_id = %s", (match_id,)
            )
            nxt = cur.fetchone()
            if nxt["next_match_id"]:
                _advance_winner(cur, nxt["next_match_id"], nxt["next_slot"], team1)
        elif team1 is None:
            cur.execute("""
                UPDATE matches SET team2_id = %s, winner_team_id = %s, status = 'bye'
                WHERE match_id = %s
            """, (team2, team2, match_id))
            cur.execute(
                "SELECT next_match_id, next_slot FROM matches WHERE match_id = %s", (match_id,)
            )
            nxt = cur.fetchone()
            if nxt["next_match_id"]:
                _advance_winner(cur, nxt["next_match_id"], nxt["next_slot"], team2)
        else:
            cur.execute(
                "UPDATE matches SET team1_id = %s, team2_id = %s WHERE match_id = %s",
                (team1, team2, match_id),
            )

    return len(match_map)


@bp.route("/<int:tournament_id>/generate", methods=["POST"])
def generate_bracket(tournament_id):
    data = request.get_json(silent=True) or {}
    org_id  = data.get("organizer_id")
    best_of = data.get("best_of", 1)

    if best_of not in (1, 3, 5):
        return jsonify({"error": "best_of must be 1, 3, or 5"}), 400

    conn = db.get_db()
    with conn.cursor(row_factory=__import__("psycopg").rows.dict_row) as cur:
        try:
            count = _build_bracket(cur, tournament_id, org_id, best_of=best_of)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    return jsonify({"matches_created": count, "best_of": best_of}), 201


# ---------------------------------------------------------------------------
# FR-23  –  Update best_of format for an entire round
# PATCH /matches/<match_id>/format
# Body JSON: { "best_of": 1|3|5 }
# Updates all matches in the same (tournament_id, round_no) atomically.
# Rejected if any match in that round is already completed.
# ---------------------------------------------------------------------------

@bp.route("/<int:match_id>/format", methods=["PATCH"])
def set_match_format(match_id):
    data = request.get_json(silent=True) or {}
    best_of = data.get("best_of")

    if best_of not in (1, 3, 5):
        return jsonify({"error": "best_of must be 1, 3, or 5"}), 400

    conn = db.get_db()
    with conn.cursor(row_factory=__import__("psycopg").rows.dict_row) as cur:
        cur.execute(
            "SELECT tournament_id, round_no, status FROM matches WHERE match_id = %s",
            (match_id,),
        )
        match = cur.fetchone()
        if not match:
            return jsonify({"error": "match not found"}), 404
        if match["status"] == "bye":
            return jsonify({"error": "cannot change format of a bye match"}), 400

        t_id    = match["tournament_id"]
        round_no = match["round_no"]

        # Reject if any match in the round is already completed.
        cur.execute("""
            SELECT COUNT(*) AS n FROM matches
            WHERE tournament_id = %s AND round_no = %s AND status = 'completed'
        """, (t_id, round_no))
        if cur.fetchone()["n"] > 0:
            return jsonify({
                "error": "cannot change format: a match in this round is already completed"
            }), 409

        # Update every match in the round (non-bye ones) atomically.
        cur.execute("""
            UPDATE matches SET best_of = %s
            WHERE tournament_id = %s AND round_no = %s AND status <> 'bye'
        """, (best_of, t_id, round_no))

    return jsonify({"ok": True, "tournament_id": t_id, "round_no": round_no, "best_of": best_of})


# ---------------------------------------------------------------------------
# FR-24, FR-25, FR-28  –  Enter or correct a match result
# PATCH /matches/<match_id>/result
# Body JSON: { "team1_score": int, "team2_score": int,
#              "winner_team_id": int, "entered_by": int }
# ---------------------------------------------------------------------------

@bp.route("/<int:match_id>/result", methods=["PATCH"])
def enter_result(match_id):
    data = request.get_json(silent=True) or {}
    t1s        = data.get("team1_score")
    t2s        = data.get("team2_score")
    winner_id  = data.get("winner_team_id")
    entered_by = data.get("entered_by")

    if None in (t1s, t2s, winner_id):
        return jsonify({"error": "team1_score, team2_score and winner_team_id are required"}), 400

    conn = db.get_db()
    with conn.cursor(row_factory=__import__("psycopg").rows.dict_row) as cur:
        cur.execute("""
            SELECT match_id, status, next_match_id, next_slot,
                   team1_id, team2_id, best_of
            FROM matches WHERE match_id = %s
        """, (match_id,))
        match = cur.fetchone()
        if not match:
            return jsonify({"error": "match not found"}), 404
        if match["status"] == "bye":
            return jsonify({"error": "cannot set result on a bye match"}), 400

        # Both teams must be assigned before a result can be entered.
        if not match["team1_id"] or not match["team2_id"]:
            return jsonify({"error": "teams not yet assigned – previous round must complete first"}), 409

        # FR-28: correction is allowed only while the next match has not started.
        if match["status"] == "completed" and match["next_match_id"]:
            cur.execute("""
                SELECT 1 FROM matches
                WHERE match_id = %s
                  AND (status = 'completed'
                       OR (scheduled_at IS NOT NULL AND scheduled_at <= now()))
            """, (match["next_match_id"],))
            if cur.fetchone():
                return jsonify({"error": "cannot correct result – next match has already started"}), 409

        if winner_id not in (match["team1_id"], match["team2_id"]):
            return jsonify({"error": "winner_team_id must be one of the two teams"}), 400

        err = _validate_bo_scores(
            t1s, t2s, winner_id,
            match["team1_id"], match["team2_id"],
            match["best_of"],
        )
        if err:
            return jsonify({"error": err}), 400

        cur.execute("""
            UPDATE matches
            SET team1_score       = %s,
                team2_score       = %s,
                winner_team_id    = %s,
                status            = 'completed',
                result_entered_by = %s,
                completed_at      = now()
            WHERE match_id = %s
        """, (t1s, t2s, winner_id, entered_by, match_id))

        if match["next_match_id"]:
            _advance_winner(cur, match["next_match_id"], match["next_slot"], winner_id)

        cur.execute("""
            UPDATE result_reports
            SET status = 'closed', reviewed_at = now()
            WHERE match_id = %s AND status = 'pending'
        """, (match_id,))

    return jsonify({"ok": True, "match_id": match_id})


# ---------------------------------------------------------------------------
# FR-27  –  Submit a result report (captain self-report)
# POST /matches/<match_id>/reports
# Body JSON: { "reported_by": int, "reporting_team_id": int,
#              "team1_score": int, "team2_score": int, "winner_team_id": int }
# ---------------------------------------------------------------------------

@bp.route("/<int:match_id>/reports", methods=["POST"])
def submit_report(match_id):
    data = request.get_json(silent=True) or {}
    reported_by       = data.get("reported_by")
    reporting_team_id = data.get("reporting_team_id")
    t1s               = data.get("team1_score")
    t2s               = data.get("team2_score")
    winner_id         = data.get("winner_team_id")

    if None in (reported_by, reporting_team_id, t1s, t2s, winner_id):
        return jsonify({"error": "all fields are required"}), 400

    conn = db.get_db()
    with conn.cursor(row_factory=__import__("psycopg").rows.dict_row) as cur:
        cur.execute("""
            SELECT match_id, status, team1_id, team2_id, best_of
            FROM matches WHERE match_id = %s
        """, (match_id,))
        match = cur.fetchone()
        if not match:
            return jsonify({"error": "match not found"}), 404
        if match["status"] not in ("pending", "scheduled"):
            return jsonify({"error": "match is not in a reportable state"}), 400

        # Both teams must be assigned.
        if not match["team1_id"] or not match["team2_id"]:
            return jsonify({"error": "teams not yet assigned – previous round must complete first"}), 409

        if reporting_team_id not in (match["team1_id"], match["team2_id"]):
            return jsonify({"error": "reporting_team_id must be one of the two teams"}), 400
        if winner_id not in (match["team1_id"], match["team2_id"]):
            return jsonify({"error": "winner_team_id must be one of the two teams"}), 400

        err = _validate_bo_scores(
            t1s, t2s, winner_id,
            match["team1_id"], match["team2_id"],
            match["best_of"],
        )
        if err:
            return jsonify({"error": err}), 400

        try:
            cur.execute("""
                INSERT INTO result_reports
                    (match_id, reported_by, reporting_team_id, team1_score, team2_score, winner_team_id)
                VALUES (%s, %s, %s, %s, %s, %s)
                RETURNING report_id
            """, (match_id, reported_by, reporting_team_id, t1s, t2s, winner_id))
            report_id = cur.fetchone()["report_id"]
        except psycopg.errors.UniqueViolation:
            return jsonify({"error": "this team has already submitted a report for this match"}), 409

    return jsonify({"report_id": report_id}), 201


# ---------------------------------------------------------------------------
# GET /matches/<match_id>/reports  –  list reports for a match
# ---------------------------------------------------------------------------

@bp.route("/<int:match_id>/reports", methods=["GET"])
def list_reports(match_id):
    rows = db.query_all("""
        SELECT
            rr.report_id, rr.status,
            u.username    AS reported_by_username,
            rt.name       AS reporting_team_name,
            rr.team1_score, rr.team2_score,
            wt.name       AS winner_team_name,
            rr.created_at
        FROM result_reports rr
        JOIN users u  ON u.user_id   = rr.reported_by
        JOIN teams rt ON rt.team_id  = rr.reporting_team_id
        JOIN teams wt ON wt.team_id  = rr.winner_team_id
        WHERE rr.match_id = %s
        ORDER BY rr.created_at
    """, (match_id,))
    return jsonify([dict(r) for r in rows])


# ---------------------------------------------------------------------------
# Q-09  –  Matches waiting for the organizer (conflicting or pending reports)
# GET /matches/needs-review
# ---------------------------------------------------------------------------

@bp.route("/needs-review", methods=["GET"])
def needs_review():
    """Return incomplete matches that have pending captain reports.
    Flags the ones where the two captains disagree on the winner (conflict = true).
    """
    rows = db.query_all("""
        SELECT
            m.match_id,
            m.tournament_id,
            m.round_no,
            m.match_no,
            m.best_of,
            t1.name                               AS team1_name,
            t2.name                               AS team2_name,
            COUNT(rr.report_id)                   AS pending_reports,
            COUNT(DISTINCT rr.winner_team_id) > 1 AS conflict
        FROM matches m
        LEFT JOIN teams t1 ON t1.team_id = m.team1_id
        LEFT JOIN teams t2 ON t2.team_id = m.team2_id
        JOIN result_reports rr
            ON rr.match_id = m.match_id AND rr.status = 'pending'
        WHERE m.status NOT IN ('completed', 'bye')
          AND m.winner_team_id IS NULL
        GROUP BY m.match_id, m.tournament_id, m.round_no, m.match_no, m.best_of,
                 t1.name, t2.name
        HAVING COUNT(rr.report_id) > 0
        ORDER BY conflict DESC, m.tournament_id, m.round_no, m.match_no
    """)
    return jsonify([dict(r) for r in rows])


# ---------------------------------------------------------------------------
# Q-08  –  A team's path to the final (recursive CTE)
# GET /matches/<tournament_id>/path/<team_id>
# ---------------------------------------------------------------------------

@bp.route("/<int:tournament_id>/path/<int:team_id>", methods=["GET"])
def team_path(tournament_id, team_id):
    """Return, in round order, every match of team_id's bracket path:
    their first-round match and each subsequent match they won into."""
    rows = db.query_all("""
        WITH RECURSIVE path AS (
            -- Anchor: the round-1 match containing this team
            SELECT m.match_id, m.round_no, m.match_no,
                   m.team1_id, m.team2_id, m.winner_team_id,
                   m.team1_score, m.team2_score,
                   m.next_match_id, m.next_slot, m.status, m.best_of
            FROM matches m
            WHERE m.tournament_id = %s
              AND %s IN (m.team1_id, m.team2_id)
              AND m.round_no = 1

            UNION ALL

            -- Recursive: follow next_match_id as long as this team won
            SELECT m.match_id, m.round_no, m.match_no,
                   m.team1_id, m.team2_id, m.winner_team_id,
                   m.team1_score, m.team2_score,
                   m.next_match_id, m.next_slot, m.status, m.best_of
            FROM matches m
            JOIN path p ON m.match_id = p.next_match_id
            WHERE p.winner_team_id = %s
        )
        SELECT
            p.match_id,
            p.round_no,
            p.match_no,
            p.best_of,
            t1.name  AS team1_name,
            t2.name  AS team2_name,
            tw.name  AS winner_name,
            p.status,
            p.team1_score,
            p.team2_score
        FROM path p
        LEFT JOIN teams t1 ON t1.team_id = p.team1_id
        LEFT JOIN teams t2 ON t2.team_id = p.team2_id
        LEFT JOIN teams tw ON tw.team_id = p.winner_team_id
        ORDER BY p.round_no
    """, (tournament_id, team_id, team_id))

    if not rows:
        return jsonify({"error": "team has no matches in this tournament"}), 404

    return jsonify([dict(r) for r in rows])
