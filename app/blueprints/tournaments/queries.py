from app.db import get_db

def create_tournament(
    game_id,
    organizer_id,
    name,
    description,
    start_date,
    end_date,
    max_teams,
    prize_pool
):
    db = get_db()
    cur = db.cursor()

    cur.execute(
        """
        INSERT INTO tournaments (
            game_id, organizer_id, name, description,
            start_date, end_date, max_teams, prize_pool
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
        RETURNING tournament_id;
        """,
        (
            game_id, organizer_id, name, description,
            start_date, end_date, max_teams, prize_pool
        )
    )

    row = cur.fetchone()
    tournament_id = row["tournament_id"]

    db.commit()
    cur.close()

    return tournament_id


def update_tournament(
    tournament_id,
    game_id,
    name,
    description,
    start_date,
    end_date,
    max_teams,
    prize_pool
):
    db = get_db()
    cur = db.cursor()

    cur.execute(
        """
        UPDATE tournaments
        SET
            game_id = %s,
            name = %s,
            description = %s,
            start_date = %s,
            end_date = %s,
            max_teams = %s,
            prize_pool = %s
        WHERE tournament_id = %s
        RETURNING tournament_id;
        """,
        (
            game_id, name, description,
            start_date, end_date, max_teams,
            prize_pool, tournament_id
        )
    )

    result = cur.fetchone()
    db.commit()
    cur.close()

    return result["tournament_id"] if result else None


def cancel_tournament(tournament_id):
    db = get_db()
    cur = db.cursor()

    cur.execute(
        """
        UPDATE tournaments
        SET status = 'cancelled'
        WHERE tournament_id = %s
          AND status NOT IN ('finished', 'cancelled')
        RETURNING tournament_id;
        """,
        (tournament_id,)
    )

    result = cur.fetchone()
    db.commit()
    cur.close()

    return result["tournament_id"] if result else None


