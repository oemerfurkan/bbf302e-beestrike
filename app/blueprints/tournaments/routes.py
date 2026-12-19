"""Tournaments and registration.

Owner:  Mehmet Raşit Arda
Tables: tournaments, registrations
Requirements: FR-15 to FR-21, NFR-07 to NFR-09

All queries are raw, parameterised SQL through app.db (no ORM).
"""
from flask import jsonify, request

from . import bp

@bp.route("/create", methods=["POST"])
def create_tournament_route():
    data = request.get_json()

    db = get_db()
    cur = db.cursor()

    try:
        # 1. Create tournament
        cur.execute(
            """
            INSERT INTO tournaments (
                game_id, organizer_id, name, description,
                start_date, end_date, max_teams, prize_pool
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING tournament_id, status;
            """,
            (
                data["game_id"],
                data["organizer_id"],
                data["name"],
                data.get("description"),
                data["start_date"],
                data["end_date"],
                data["max_teams"],
                data.get("prize_pool", 0),
            )
        )

        row = cur.fetchone()
        tournament_id = row["tournament_id"]
        initial_status = row["status"]

        # 2. Create initial status history
        cur.execute(
            """
            INSERT INTO tournament_status_history (
                tournament_id,
                old_status,
                new_status,
                changed_by,
                note
            )
            VALUES (%s, %s, %s, %s, %s);
            """,
            (
                tournament_id,
                None,
                initial_status,
                data["organizer_id"],
                "Tournament created"
            )
        )

        # 3. Commit both operations together
        db.commit()

        return jsonify({
            "message": "Tournament created",
            "tournament_id": tournament_id,
            "status": initial_status
        }), 201

    except Exception:
        db.rollback()
        raise

    finally:
        cur.close()


@bp.route("/<int:tournament_id>/status", methods=["PUT"])
def update_tournament_status_route(tournament_id):
    data = request.get_json()

    db = get_db()
    cur = db.cursor()

    try:
        # 1. Update tournament status only
        cur.execute(
            """
            UPDATE tournaments
            SET status = %s
            WHERE tournament_id = %s
            RETURNING tournament_id, status;
            """,
            (
                data["status"],
                tournament_id
            )
        )

        row = cur.fetchone()

        # Check whether the tournament exists
        if row is None:
            db.rollback()
            return jsonify({
                "error": "Tournament not found"
            }), 404

        new_status = row["status"]

        # 2. Retrieve the previous status

        cur.execute(
            """
            INSERT INTO tournament_status_history (
                tournament_id,
                old_status,
                new_status,
                changed_by,
                note
            )
            VALUES (
                %s,
                (
                    SELECT old_status
                    FROM tournament_status_history
                    WHERE tournament_id = %s
                    ORDER BY changed_at DESC, history_id DESC
                    LIMIT 1
                ),
                %s,
                %s,
                %s
            );
            """,
            (
                tournament_id,
                tournament_id,
                new_status,
                data["changed_by"],
                data.get("note")
            )
        )

        # 3. Commit both operations together
        db.commit()

        return jsonify({
            "message": "Tournament status updated",
            "tournament_id": tournament_id,
            "status": new_status
        }), 200

    except Exception:
        db.rollback()
        raise

    finally:
        cur.close()

@bp.route("/register", methods=["POST"])
def register_team_route():
    data = request.get_json()

    db = get_db()
    cur = db.cursor()

    try:
        cur.execute(
            """
            INSERT INTO registrations (
                tournament_id,
                team_id,
                status
            )
            SELECT
                t.tournament_id,
                tm.team_id,
                'pending'
            FROM tournaments t
            JOIN teams tm
                ON tm.game_id = t.game_id
            JOIN games g
                ON g.game_id = t.game_id
            WHERE
                t.tournament_id = %s
                AND tm.team_id = %s
                AND t.status = 'registration_open'
                AND tm.status = 'active'
                AND (
                    SELECT COUNT(*)
                    FROM team_memberships tmem
                    WHERE tmem.team_id = tm.team_id
                      AND tmem.left_at IS NULL
                ) = g.team_size

            ON CONFLICT (tournament_id, team_id)
            DO NOTHING

            RETURNING
                registration_id,
                tournament_id,
                team_id,
                status,
                registered_at;
            """,
            (
                data["tournament_id"],
                data["team_id"]
            )
        )

        registration = cur.fetchone()

        if registration is None:
            db.rollback()

            return jsonify({
                "error": "Registration failed. The tournament may not be open, the team may not meet the requirements, or the team may already be registered."
            }), 400

        db.commit()

        return jsonify({
            "message": "Team successfully registered",
            "registration": registration
        }), 201

    except Exception:
        db.rollback()
        raise

    finally:
        cur.close()

@bp.route("/withdraw/<int:registration_id>", methods=["PUT"])
def withdraw_registration_route(registration_id):
    data = request.get_json()

    db = get_db()
    cur = db.cursor()

    try:
        cur.execute(
            """
            UPDATE registrations
            SET status = 'withdrawn',
                seed = NULL,
                decided_by = %s,
                decided_at = NOW()
            WHERE registration_id = %s
              AND status = 'pending'
            RETURNING registration_id, tournament_id, team_id, status;
            """,
            (
                data["user_id"],
                registration_id
            )
        )

        row = cur.fetchone()

        if row is None:
            db.rollback()
            return jsonify({
                "error": "Registration not found or cannot be withdrawn"
            }), 404

        db.commit()

        return jsonify({
            "message": "Registration withdrawn successfully",
            "registration_id": row["registration_id"],
            "tournament_id": row["tournament_id"],
            "team_id": row["team_id"],
            "status": row["status"]
        }), 200

    except Exception:
        db.rollback()
        raise

    finally:
        cur.close()

@bp.route("/approve-registration", methods=["POST"])
def approve_registration():
    data = request.get_json()

    db = get_db()
    cur = db.cursor()

    try:
        cur.execute(
            """
            WITH target AS MATERIALIZED (
                SELECT
                    r.registration_id,
                    r.tournament_id
                FROM registrations r
                WHERE r.registration_id = %s
                  AND r.status = 'pending'
            ),
            locked_tournament AS MATERIALIZED (
                SELECT
                    t.tournament_id,
                    t.max_teams
                FROM tournaments t
                JOIN target tr
                  ON tr.tournament_id = t.tournament_id
                FOR UPDATE OF t
            ),
            approval AS (
                UPDATE registrations r
                SET
                    status = 'approved',
                    decided_by = %s,
                    decided_at = NOW()
                FROM target tr
                JOIN locked_tournament lt
                  ON lt.tournament_id = tr.tournament_id
                WHERE r.registration_id = tr.registration_id
                  AND (
                      SELECT COUNT(*)
                      FROM registrations existing
                      WHERE existing.tournament_id = lt.tournament_id
                        AND existing.status = 'approved'
                  ) < lt.max_teams
                RETURNING r.registration_id
            )
            SELECT
                CASE
                    WHEN EXISTS (SELECT 1 FROM approval)
                        THEN 'approved'
                    ELSE 'not_approved'
                END AS result;
            """,
            (
                data["registration_id"],
                data["decided_by"]
            )
        )

        result = cur.fetchone()["result"]

        db.commit()

        if result == "approved":
            return jsonify({
                "message": "Registration approved"
            }), 200

        return jsonify({
            "message": "Registration could not be approved. "
                       "It may already be processed or the tournament "
                       "has reached its maximum team capacity."
        }), 409

    except Exception:
        db.rollback()
        raise

    finally:
        cur.close()

@bp.route("/reject", methods=["POST"])
def reject_registration_route():
    data = request.get_json()

    db = get_db()
    cur = db.cursor()

    try:
        cur.execute(
            """
            UPDATE registrations
            SET
                status = 'rejected',
                decided_by = %s,
                decided_at = NOW()
            WHERE registration_id = %s
            RETURNING registration_id, tournament_id, team_id, status;
            """,
            (
                data["organizer_id"],
                data["registration_id"]
            )
        )

        row = cur.fetchone()

        if row is None:
            db.rollback()
            return jsonify({"error": "Registration not found"}), 404

        db.commit()

        return jsonify({
            "message": "Registration rejected",
            "registration_id": row["registration_id"],
            "tournament_id": row["tournament_id"],
            "team_id": row["team_id"],
            "status": row["status"]
        }), 200

    except Exception:
        db.rollback()
        raise

    finally:
        cur.close()

@bp.route("/search", methods=["GET"])
def get_tournaments():
    db = get_db()
    cur = db.cursor()

    try:
        # Read optional query parameters
        game_id = request.args.get("game_id", type=int)
        status = request.args.get("status")
        start_date = request.args.get("start_date")
        end_date = request.args.get("end_date")

        cur.execute(
            """
            SELECT
                t.tournament_id,
                t.name AS tournament_name,
                t.description,
                t.game_id,
                g.name AS game_name,
                t.organizer_id,
                t.status,
                t.start_date,
                t.end_date,
                t.max_teams,
                t.prize_pool,
                t.created_at
            FROM tournaments t
            JOIN games g ON t.game_id = g.game_id
            WHERE
                (%s IS NULL OR t.game_id = %s)
                AND (%s IS NULL OR t.status = %s)
                AND (%s IS NULL OR t.start_date >= %s)
                AND (%s IS NULL OR t.end_date <= %s)
            ORDER BY t.start_date ASC;
            """,
            (
                game_id, game_id,
                status, status,
                start_date, start_date,
                end_date, end_date
            )
        )

        tournaments = cur.fetchall()

        return jsonify({
            "tournaments": tournaments,
            "count": len(tournaments)
        }), 200

    finally:
        cur.close()
