"""Tournaments and registration.

Owner:  Mehmet Raşit Arda
Tables: tournaments, registrations
Requirements: FR-15 to FR-21, NFR-07 to NFR-09

All queries are raw, parameterized SQL through app.db (no ORM).
"""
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
