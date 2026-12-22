"""Fills the database with generated sample data (Milestone 2, Section 7).

Usage:  python db/seed.py

Tables are filled in foreign key order. Each member implements the generator
for their own tables. Target sizes are small for the demo; full 1 000-user
data is added in a later iteration.
"""

import datetime
import hashlib
import math
import os
import random
import secrets
from decimal import ROUND_DOWN, Decimal

import psycopg
from dotenv import load_dotenv
from faker import Faker
from werkzeug.security import generate_password_hash

_CENT = Decimal("0.01")

load_dotenv()
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/beestrike"
)

SEED = 302
fake = Faker()
Faker.seed(SEED)
random.seed(SEED)


# ---------------------------------------------------------------------------
# Users and authentication – Ömer Furkan Yürük
# ---------------------------------------------------------------------------


def seed_users(cur):
    """Insert users, roles, sessions and player profiles."""
    pw = generate_password_hash("Test1234!")

    # 1 admin, 1 organizer, 8 players
    accounts = [
        ("admin_user", "admin@beestrike.com"),
        ("org_alpha", "organizer@beestrike.com"),
        ("player_zeus", "zeus@beestrike.com"),
        ("player_ares", "ares@beestrike.com"),
        ("player_apollo", "apollo@beestrike.com"),
        ("player_hermes", "hermes@beestrike.com"),
        ("player_athena", "athena@beestrike.com"),
        ("player_poseidon", "poseidon@beestrike.com"),
        ("player_hades", "hades@beestrike.com"),
        ("player_artemis", "artemis@beestrike.com"),
    ]
    user_ids = []
    for username, email in accounts:
        cur.execute(
            """
            INSERT INTO users (username, email, password_hash, created_at)
            VALUES (%s, %s, %s, now() - INTERVAL '60 days')
            RETURNING user_id
            """,
            (username, email, pw),
        )
        user_ids.append(cur.fetchone()["user_id"])

    admin_id = user_ids[0]
    org_id = user_ids[1]
    players = user_ids[2:]

    # admin: player + organizer + admin
    for role_id in (1, 2, 3):
        cur.execute(
            """
            INSERT INTO user_roles (user_id, role_id, granted_by, granted_at)
            VALUES (%s, %s, %s, now() - INTERVAL '60 days')
            """,
            (admin_id, role_id, None if role_id == 1 else admin_id),
        )

    # organizer: player + organizer
    for role_id in (1, 2):
        cur.execute(
            """
            INSERT INTO user_roles (user_id, role_id, granted_by, granted_at)
            VALUES (%s, %s, %s, now() - INTERVAL '60 days')
            """,
            (org_id, role_id, None if role_id == 1 else admin_id),
        )

    # players: player role
    for pid in players:
        cur.execute(
            """
            INSERT INTO user_roles (user_id, role_id, granted_by, granted_at)
            VALUES (%s, 1, NULL, now() - INTERVAL '60 days')
            """,
            (pid,),
        )

    # one open session per player
    for pid in players:
        tok = hashlib.sha256(secrets.token_bytes(32)).hexdigest()
        cur.execute(
            "INSERT INTO user_sessions (user_id, token_hash) VALUES (%s, %s)",
            (pid, tok),
        )

    # player profiles
    gamertags = [
        "Zeus_GG",
        "AresFrags",
        "ApolloAim",
        "HermesRush",
        "AthenaStrats",
        "PoseidonWave",
        "HadesClutch",
        "ArtemisPrecision",
    ]
    countries = ["TR", "US", "DE", "FR", "GB", "BR", "KR", "JP"]
    for pid, gt, cc in zip(players, gamertags, countries):
        cur.execute(
            "INSERT INTO player_profiles (user_id, gamertag, country_code, bio) VALUES (%s, %s, %s, %s)",
            (pid, gt, cc, f"Professional esports player – {gt}"),
        )

    print(f"  users: {len(user_ids)}, profiles: {len(players)}")


# ---------------------------------------------------------------------------
# Teams and games – Doğukan Duran
# ---------------------------------------------------------------------------


def seed_teams(cur):
    """Insert games, teams, memberships and a few join requests."""
    cur.execute(
        """
        INSERT INTO games (name, genre, team_size, created_at)
        VALUES (%s, %s, %s, now() - INTERVAL '60 days')
        RETURNING game_id
        """,
        ("1v1 Duel", "Fighting", 1),
    )
    game_id = cur.fetchone()["game_id"]

    # Fetch the 8 player users (those who have only the player role)
    cur.execute("""
        SELECT u.user_id FROM users u
        JOIN user_roles ur ON ur.user_id = u.user_id AND ur.role_id = 1
        WHERE NOT EXISTS (
            SELECT 1 FROM user_roles ur2
            WHERE ur2.user_id = u.user_id AND ur2.role_id IN (2, 3)
        )
        ORDER BY u.user_id
        LIMIT 8
    """)
    player_ids = [r["user_id"] for r in cur.fetchall()]

    team_defs = [
        ("Team Olympus", "OLY"),
        ("Team Sparta", "SPR"),
        ("Team Athens", "ATH"),
        ("Team Troy", "TRY"),
        ("Team Corinth", "COR"),
        ("Team Thebes", "THE"),
        ("Team Argos", "ARG"),
        ("Team Delphi", "DEL"),
    ]

    for (name, tag), captain_id in zip(team_defs, player_ids):
        cur.execute(
            """
            INSERT INTO teams (game_id, name, tag, captain_id, created_at)
            VALUES (%s, %s, %s, %s, now() - INTERVAL '30 days')
            RETURNING team_id
            """,
            (game_id, name, tag, captain_id),
        )
        team_id = cur.fetchone()["team_id"]
        cur.execute(
            """
            INSERT INTO team_memberships (team_id, user_id, joined_at)
            VALUES (%s, %s, now() - INTERVAL '30 days')
            """,
            (team_id, captain_id),
        )

    print(f"  games: 1, teams: {len(team_defs)}, memberships: {len(team_defs)}")


# ---------------------------------------------------------------------------
# Tournaments and registration – Mehmet Raşit Arda
# ---------------------------------------------------------------------------


def seed_tournaments(cur):
    """Insert an ongoing tournament with chronological status history and approved registrations.

    The tournament stays 'ongoing' here so seed_matches can play out the bracket
    and seed_results can transition it to 'finished' and record placements in
    logical order.
    """
    cur.execute(
        "SELECT u.user_id FROM users u JOIN user_roles ur ON ur.user_id = u.user_id WHERE ur.role_id = 2 LIMIT 1"
    )
    org_id = cur.fetchone()["user_id"]

    cur.execute("SELECT game_id FROM games LIMIT 1")
    game_id = cur.fetchone()["game_id"]

    today = datetime.date.today()
    cur.execute(
        """
        INSERT INTO tournaments
            (game_id, organizer_id, name, description, status,
             start_date, end_date, max_teams, prize_pool, created_at)
        VALUES (%s, %s, %s, %s, 'ongoing', %s, %s, 8, %s, now() - INTERVAL '20 days')
        RETURNING tournament_id
    """,
        (
            game_id,
            org_id,
            "BeeStrike Open 2026",
            "Demo tournament – BBF 302E Fall 2026",
            today - datetime.timedelta(days=14),
            today - datetime.timedelta(days=7),
            Decimal("1000.00"),
        ),
    )
    t_id = cur.fetchone()["tournament_id"]

    # Chronological status history up to 'ongoing' ('finished' is logged by seed_results)
    transitions = [
        (None, "draft", 20),
        ("draft", "registration_open", 18),
        ("registration_open", "registration_closed", 15),
        ("registration_closed", "ongoing", 14),
    ]
    for old_st, new_st, days_ago in transitions:
        cur.execute(
            """
            INSERT INTO tournament_status_history
                (tournament_id, old_status, new_status, changed_by, changed_at)
            VALUES (%s, %s, %s, %s, now() - (%s || ' days')::INTERVAL)
            """,
            (t_id, old_st, new_st, org_id, days_ago),
        )

    # Register all 8 teams with seeds 1–8 during the registration_open window
    cur.execute("SELECT team_id FROM teams ORDER BY team_id LIMIT 8")
    team_ids = [r["team_id"] for r in cur.fetchall()]
    for seed, tid in enumerate(team_ids, 1):
        cur.execute(
            """
            INSERT INTO registrations
                (tournament_id, team_id, status, seed, registered_at, decided_by, decided_at)
            VALUES (
                %s, %s, 'approved', %s,
                now() - INTERVAL '17 days',
                %s,
                now() - INTERVAL '16 days'
            )
        """,
            (t_id, tid, seed, org_id),
        )

    print(f"  tournaments: 1, registrations: {len(team_ids)}")


# ---------------------------------------------------------------------------
# Matches and brackets – Muhammet Ahmet Saydam
# ---------------------------------------------------------------------------


def _advance_winner(cur, next_match_id, next_slot, winner_id):
    """Place winner into the correct slot of the next match."""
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


def _bo_scores(best_of, team1_wins):
    """Return (team1_score, team2_score) for a Bo<best_of> series.
    If team1_wins is True, team1 wins with the required map count.
    The loser gets a random number of maps (0 to wins_needed-1).
    """
    wins_needed = (best_of + 1) // 2
    loser_maps = random.randint(0, wins_needed - 1)
    if team1_wins:
        return wins_needed, loser_maps
    return loser_maps, wins_needed


def _round_best_of(round_no, total_rounds):
    """Pick best_of for a round: Bo3 for early rounds, Bo5 for the final."""
    if round_no == total_rounds:  # final
        return 5
    return 3


def seed_matches(cur):
    """Generate a single-elimination bracket and play it out for the ongoing tournament."""
    cur.execute(
        "SELECT tournament_id FROM tournaments WHERE status = 'ongoing' LIMIT 1"
    )
    row = cur.fetchone()
    if not row:
        print("  no ongoing tournament – skipping matches")
        return
    tournament_id = row["tournament_id"]

    cur.execute(
        "SELECT u.user_id FROM users u JOIN user_roles ur ON ur.user_id = u.user_id WHERE ur.role_id = 2 LIMIT 1"
    )
    org_id = cur.fetchone()["user_id"]

    # Approved teams ordered by seed
    cur.execute(
        """
        SELECT team_id, seed FROM registrations
        WHERE tournament_id = %s AND status = 'approved'
        ORDER BY seed
    """,
        (tournament_id,),
    )
    team_rows = cur.fetchall()
    team_ids = [r["team_id"] for r in team_rows]
    n = len(team_ids)
    if n < 2:
        print("  not enough teams")
        return

    rounds = math.ceil(math.log2(n))
    bracket_size = 2**rounds  # 8 for 8 teams

    # Pad with None for byes (none needed here since 8 = 2^3)
    while len(team_ids) < bracket_size:
        team_ids.append(None)

    # --- Build bracket from final backwards ---
    # match_map: (round_no, match_no) -> match_id
    match_map = {}

    for r in range(rounds, 0, -1):
        n_matches = 2 ** (rounds - r)
        for m in range(1, n_matches + 1):
            if r < rounds:
                # This match feeds into next round
                next_match_no = math.ceil(m / 2)
                next_slot = 1 if m % 2 == 1 else 2
                next_match_id = match_map[(r + 1, next_match_no)]
            else:
                next_match_id = None
                next_slot = None

            cur.execute(
                """
                INSERT INTO matches
                    (tournament_id, round_no, match_no, status,
                     next_match_id, next_slot, best_of)
                VALUES (%s, %s, %s, 'pending', %s, %s, %s)
                RETURNING match_id
            """,
                (
                    tournament_id,
                    r,
                    m,
                    next_match_id,
                    next_slot,
                    _round_best_of(r, rounds),
                ),
            )
            match_map[(r, m)] = cur.fetchone()["match_id"]

    # --- Assign teams to round-1 slots (seed i vs seed n+1-i) ---
    n_r1 = bracket_size // 2  # 4
    for m in range(1, n_r1 + 1):
        team1 = team_ids[m - 1]  # seed m (top)
        team2 = team_ids[bracket_size - m]  # seed (bracket_size+1-m) (bottom)
        match_id = match_map[(1, m)]

        if team2 is None:
            # Bye: team1 advances automatically
            cur.execute(
                """
                UPDATE matches SET team1_id = %s, winner_team_id = %s, status = 'bye'
                WHERE match_id = %s
            """,
                (team1, team1, match_id),
            )
            cur.execute(
                "SELECT next_match_id, next_slot FROM matches WHERE match_id = %s",
                (match_id,),
            )
            nxt = cur.fetchone()
            if nxt["next_match_id"]:
                _advance_winner(cur, nxt["next_match_id"], nxt["next_slot"], team1)
        elif team1 is None:
            cur.execute(
                """
                UPDATE matches SET team2_id = %s, winner_team_id = %s, status = 'bye'
                WHERE match_id = %s
            """,
                (team2, team2, match_id),
            )
            cur.execute(
                "SELECT next_match_id, next_slot FROM matches WHERE match_id = %s",
                (match_id,),
            )
            nxt = cur.fetchone()
            if nxt["next_match_id"]:
                _advance_winner(cur, nxt["next_match_id"], nxt["next_slot"], team2)
        else:
            cur.execute(
                "UPDATE matches SET team1_id = %s, team2_id = %s WHERE match_id = %s",
                (team1, team2, match_id),
            )

    # --- Play every match round by round ---
    total_matches = 0
    for r in range(1, rounds + 1):
        n_matches = 2 ** (rounds - r)
        for m in range(1, n_matches + 1):
            match_id = match_map[(r, m)]
            cur.execute(
                "SELECT team1_id, team2_id, status, next_match_id, next_slot, best_of FROM matches WHERE match_id = %s",
                (match_id,),
            )
            match = cur.fetchone()

            if match["status"] == "bye":
                continue
            if not match["team1_id"] or not match["team2_id"]:
                continue

            winner_id = random.choice([match["team1_id"], match["team2_id"]])
            team1_wins = winner_id == match["team1_id"]
            t1s, t2s = _bo_scores(match["best_of"], team1_wins)

            # Keep match timestamps inside [start_date (-14d), end_date (-7d)]
            # and after team_memberships.joined_at (-30d).
            days_ago = 8 + (rounds - r) * 2
            cur.execute(
                """
                UPDATE matches
                SET team1_score       = %s,
                    team2_score       = %s,
                    winner_team_id    = %s,
                    status            = 'completed',
                    result_entered_by = %s,
                    scheduled_at      = now() - (%s || ' days')::INTERVAL - INTERVAL '1 hour',
                    completed_at      = now() - (%s || ' days')::INTERVAL
                WHERE match_id = %s
            """,
                (t1s, t2s, winner_id, org_id, days_ago, days_ago, match_id),
            )
            total_matches += 1

            if match["next_match_id"]:
                _advance_winner(
                    cur, match["next_match_id"], match["next_slot"], winner_id
                )

    print(f"  matches created: {len(match_map)}, played: {total_matches}")


# ---------------------------------------------------------------------------
# Results history and statistics – Emre Erbekin
# ---------------------------------------------------------------------------


def seed_results(cur):
    """Finish the completed ongoing tournament, log status history, and insert exact Decimal placements."""
    cur.execute(
        """
        SELECT tournament_id, organizer_id, prize_pool
        FROM tournaments
        WHERE status = 'ongoing'
        LIMIT 1
        """
    )
    t = cur.fetchone()
    if not t:
        print("  no ongoing tournament – skipping placements")
        return

    t_id = t["tournament_id"]
    org_id = t["organizer_id"]
    prize_pool = Decimal(t["prize_pool"])

    cur.execute(
        """
        SELECT round_no, team1_id, team2_id, winner_team_id, next_match_id
        FROM matches
        WHERE tournament_id = %s AND status = 'completed'
        ORDER BY round_no DESC, match_no ASC
    """,
        (t_id,),
    )
    matches_list = cur.fetchall()

    if not matches_list:
        print("  no completed matches – skipping placements")
        return

    final_matches = [m for m in matches_list if m["next_match_id"] is None]
    if len(final_matches) != 1 or final_matches[0]["winner_team_id"] is None:
        print("  final match not completed – skipping placements")
        return

    champion_id = final_matches[0]["winner_team_id"]

    losers_by_round: dict[int, list[int]] = {}
    for m in matches_list:
        loser = m["team2_id"] if m["winner_team_id"] == m["team1_id"] else m["team1_id"]
        if loser is not None:
            losers_by_round.setdefault(m["round_no"], []).append(loser)

    total_teams = 1 + sum(len(ids) for ids in losers_by_round.values())

    # BS-003 exact Decimal prize split with ROUND_DOWN (never exceeds prize_pool)
    if total_teams == 2:
        first_prize = (prize_pool * Decimal("0.70")).quantize(
            _CENT, rounding=ROUND_DOWN
        )
        second_prize = (prize_pool * Decimal("0.30")).quantize(
            _CENT, rounding=ROUND_DOWN
        )
        third_pool = Decimal("0.00")
    else:
        first_prize = (prize_pool * Decimal("0.50")).quantize(
            _CENT, rounding=ROUND_DOWN
        )
        second_prize = (prize_pool * Decimal("0.30")).quantize(
            _CENT, rounding=ROUND_DOWN
        )
        third_pool = (prize_pool * Decimal("0.20")).quantize(_CENT, rounding=ROUND_DOWN)

    # 1. Transition tournament to 'finished' and append status history
    cur.execute(
        "UPDATE tournaments SET status = 'finished' WHERE tournament_id = %s",
        (t_id,),
    )
    cur.execute(
        """
        INSERT INTO tournament_status_history
            (tournament_id, old_status, new_status, changed_by, changed_at, note)
        VALUES (%s, 'ongoing', 'finished', %s, now() - INTERVAL '7 days', %s)
        """,
        (t_id, org_id, "Final match completed; placements recorded."),
    )

    # 2. Insert frozen placement tiers (BCNF) and team placement assignments
    tier_rows = [
        (t_id, 1, 1, None, first_prize),
    ]
    placement_rows = [
        (t_id, champion_id, 1),
    ]

    next_place = 2
    for r in sorted(losers_by_round.keys(), reverse=True):
        losers = losers_by_round[r]
        place_from = next_place
        place_to = next_place + len(losers) - 1

        if place_from == 2:
            prize = second_prize
        elif place_from == 3:
            prize = (third_pool / Decimal(len(losers))).quantize(
                _CENT, rounding=ROUND_DOWN
            )
        else:
            prize = Decimal("0.00")

        tier_rows.append((t_id, place_from, place_to, r, prize))
        for team_id in losers:
            placement_rows.append((t_id, team_id, place_from))

        next_place += len(losers)

    cur.executemany(
        """
        INSERT INTO placement_tiers
            (tournament_id, place_from, place_to, eliminated_round, prize_amount)
        VALUES (%s, %s, %s, %s, %s)
        """,
        tier_rows,
    )

    cur.executemany(
        """
        INSERT INTO placements
            (tournament_id, team_id, place_from, recorded_at)
        VALUES (%s, %s, %s, now() - INTERVAL '7 days')
        """,
        placement_rows,
    )

    print(f"  placement_tiers: {len(tier_rows)}, placements: {len(placement_rows)}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

STEPS = [seed_users, seed_teams, seed_tournaments, seed_matches, seed_results]


def main():
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor(row_factory=psycopg.rows.dict_row) as cur:
            for step in STEPS:
                print(f"→ {step.__name__} …")
                try:
                    step(cur)
                except NotImplementedError:
                    print(f"  skipped (not implemented yet)")
                    continue
        conn.commit()
    print("\nSeed complete.")


if __name__ == "__main__":
    main()
