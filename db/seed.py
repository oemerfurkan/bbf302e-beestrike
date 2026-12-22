"""Deterministic rich demo dataset for BeeStrike (SEED=302).

Usage:
    python dbtool.py reset
    python dbtool.py apply
    python db/seed.py

Populates all 16 tables in foreign-key order with realistic data spanning every
tournament lifecycle stage (draft, registration_open, registration_closed with
bye, ongoing with conflicting captain reports, finished with frozen placements,
and cancelled), plus recruiting squads with join requests, disbanded team roster
history, and configurable protected bootstrap administrators from ``Config.ADMINS``.
"""
from __future__ import annotations

import datetime
import hashlib
import math
import os
import random
import secrets
import sys
from decimal import ROUND_DOWN, Decimal
from pathlib import Path

import psycopg
from dotenv import load_dotenv
from faker import Faker
from psycopg.rows import dict_row
from werkzeug.security import generate_password_hash

# Ensure repo root is importable when invoked as `python db/seed.py`
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from app.system.users import ensure_bootstrap_admins  # noqa: E402
from config import Config  # noqa: E402

_CENT = Decimal("0.01")

load_dotenv()
DATABASE_URL = os.environ.get("DATABASE_URL", Config.DATABASE_URL)

SEED = 302
fake = Faker()
Faker.seed(SEED)
random.seed(SEED)

DEMO_PASSWORD = "Test1234!"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _advance_winner(cur, next_match_id: int, next_slot: int, winner_id: int) -> None:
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


def _bo_scores(best_of: int, team1_wins: bool) -> tuple[int, int]:
    wins_needed = (best_of + 1) // 2
    loser_maps = random.randint(0, wins_needed - 1)
    return (wins_needed, loser_maps) if team1_wins else (loser_maps, wins_needed)


def _build_bracket_rows(
    cur,
    tournament_id: int,
    team_ids: list[int],
    round_bo_fn,
) -> tuple[dict[tuple[int, int], int], int]:
    """Build single-elimination match rows (with byes auto-advanced) and return (match_map, rounds)."""
    n = len(team_ids)
    rounds = math.ceil(math.log2(n))
    bracket_size = 2 ** rounds
    slots: list[int | None] = list(team_ids) + [None] * (bracket_size - n)

    match_map: dict[tuple[int, int], int] = {}
    for r in range(rounds, 0, -1):
        n_matches = 2 ** (rounds - r)
        bo = round_bo_fn(r, rounds)
        for m in range(1, n_matches + 1):
            if r < rounds:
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
                (tournament_id, r, m, next_match_id, next_slot, bo),
            )
            match_map[(r, m)] = cur.fetchone()["match_id"]

    for m in range(1, bracket_size // 2 + 1):
        team1 = slots[m - 1]
        team2 = slots[bracket_size - m]
        match_id = match_map[(1, m)]
        if team2 is None:
            cur.execute(
                """
                UPDATE matches
                SET team1_id = %s, winner_team_id = %s, status = 'bye'
                WHERE match_id = %s
                RETURNING next_match_id, next_slot
                """,
                (team1, team1, match_id),
            )
            nxt = cur.fetchone()
            if nxt["next_match_id"] and team1 is not None:
                _advance_winner(cur, nxt["next_match_id"], nxt["next_slot"], team1)
        elif team1 is None:
            cur.execute(
                """
                UPDATE matches
                SET team2_id = %s, winner_team_id = %s, status = 'bye'
                WHERE match_id = %s
                RETURNING next_match_id, next_slot
                """,
                (team2, team2, match_id),
            )
            nxt = cur.fetchone()
            if nxt["next_match_id"]:
                _advance_winner(cur, nxt["next_match_id"], nxt["next_slot"], team2)
        else:
            cur.execute(
                "UPDATE matches SET team1_id = %s, team2_id = %s WHERE match_id = %s",
                (team1, team2, match_id),
            )

    return match_map, rounds


def _record_placements(cur, tournament_id: int, org_id: int, prize_pool: Decimal, finished_days_ago: int, note: str) -> None:
    cur.execute(
        """
        SELECT round_no, team1_id, team2_id, winner_team_id, next_match_id
        FROM matches
        WHERE tournament_id = %s AND status = 'completed'
        ORDER BY round_no DESC, match_no ASC
        """,
        (tournament_id,),
    )
    matches_list = cur.fetchall()
    final_match = next(m for m in matches_list if m["next_match_id"] is None)
    champion_id = final_match["winner_team_id"]

    losers_by_round: dict[int, list[int]] = {}
    for m in matches_list:
        loser = m["team2_id"] if m["winner_team_id"] == m["team1_id"] else m["team1_id"]
        if loser is not None:
            losers_by_round.setdefault(m["round_no"], []).append(loser)

    total_teams = 1 + sum(len(ids) for ids in losers_by_round.values())
    if total_teams == 2:
        first_prize = (prize_pool * Decimal("0.70")).quantize(_CENT, rounding=ROUND_DOWN)
        second_prize = (prize_pool * Decimal("0.30")).quantize(_CENT, rounding=ROUND_DOWN)
        third_pool = Decimal("0.00")
    else:
        first_prize = (prize_pool * Decimal("0.50")).quantize(_CENT, rounding=ROUND_DOWN)
        second_prize = (prize_pool * Decimal("0.30")).quantize(_CENT, rounding=ROUND_DOWN)
        third_pool = (prize_pool * Decimal("0.20")).quantize(_CENT, rounding=ROUND_DOWN)

    cur.execute(
        "UPDATE tournaments SET status = 'finished' WHERE tournament_id = %s",
        (tournament_id,),
    )
    cur.execute(
        """
        INSERT INTO tournament_status_history
            (tournament_id, old_status, new_status, changed_by, changed_at, note)
        VALUES (%s, 'ongoing', 'finished', %s, now() - (%s || ' days')::INTERVAL, %s)
        """,
        (tournament_id, org_id, finished_days_ago, note),
    )

    tier_rows = [(tournament_id, 1, 1, None, first_prize)]
    placement_rows = [(tournament_id, champion_id, 1)]

    next_place = 2
    for r in sorted(losers_by_round.keys(), reverse=True):
        losers = losers_by_round[r]
        place_from = next_place
        place_to = next_place + len(losers) - 1
        if place_from == 2:
            prize = second_prize
        elif place_from == 3:
            prize = (third_pool / Decimal(len(losers))).quantize(_CENT, rounding=ROUND_DOWN)
        else:
            prize = Decimal("0.00")

        tier_rows.append((tournament_id, place_from, place_to, r, prize))
        for team_id in losers:
            placement_rows.append((tournament_id, team_id, place_from))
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
        VALUES (%s, %s, %s, now() - (%s || ' days')::INTERVAL)
        """,
        [(t, tid, pf, finished_days_ago) for (t, tid, pf) in placement_rows],
    )


# ---------------------------------------------------------------------------
# 1. Users, Roles, Sessions & Profiles
# ---------------------------------------------------------------------------

def seed_users(conn, cur) -> dict:
    """Seed bootstrap admins from Config.ADMINS, 2 organizers, and 16 players."""
    pw = generate_password_hash(DEMO_PASSWORD)

    bootstrap_admins = ensure_bootstrap_admins(conn, Config.ADMINS)
    bootstrap_admin_id = bootstrap_admins[0]["user_id"]

    # Two delegated organizers (granted_by = bootstrap_admin_id -> NOT bootstrap)
    organizers: dict[str, int] = {}
    for uname, email, gt, cc in [
        ("org_alpha", "organizer@beestrike.com", "AlphaHost", "TR"),
        ("org_nova", "nova@beestrike.com", "NovaEvents", "DE"),
    ]:
        cur.execute(
            """
            INSERT INTO users (username, email, password_hash, created_at)
            VALUES (%s, %s, %s, now() - INTERVAL '60 days')
            RETURNING user_id
            """,
            (uname, email, pw),
        )
        uid = cur.fetchone()["user_id"]
        organizers[uname] = uid
        cur.execute(
            "INSERT INTO user_roles (user_id, role_id, granted_by, granted_at) VALUES (%s, 1, NULL, now() - INTERVAL '60 days')",
            (uid,),
        )
        cur.execute(
            "INSERT INTO user_roles (user_id, role_id, granted_by, granted_at) VALUES (%s, 2, %s, now() - INTERVAL '59 days')",
            (uid, bootstrap_admin_id),
        )
        cur.execute(
            "INSERT INTO player_profiles (user_id, gamertag, country_code, bio) VALUES (%s, %s, %s, %s)",
            (uid, gt, cc, f"BeeStrike certified tournament organizer – {gt}"),
        )

    # 15 active players + 1 deactivated player
    player_specs = [
        ("player_zeus", "zeus@beestrike.com", "Zeus_GG", "TR", "Entry fragger and 1v1 specialist."),
        ("player_ares", "ares@beestrike.com", "AresFrags", "TR", "Aggressive duelist & arena striker."),
        ("player_apollo", "apollo@beestrike.com", "ApolloAim", "DE", "Sharpshooter and team strategist."),
        ("player_hermes", "hermes@beestrike.com", "HermesRush", "FR", "Fast-paced rotational player."),
        ("player_athena", "athena@beestrike.com", "AthenaStrats", "GB", "In-game leader and macro caller."),
        ("player_poseidon", "poseidon@beestrike.com", "PoseidonWave", "BR", "Clutch anchor and defensive specialist."),
        ("player_hades", "hades@beestrike.com", "HadesClutch", "KR", "High-pressure late-round finisher."),
        ("player_artemis", "artemis@beestrike.com", "ArtemisAim", "JP", "Precision sniper and aerial scorer."),
        ("player_orion", "orion@beestrike.com", "OrionPulse", "TR", "Support flex and midfield playmaker."),
        ("player_vega", "vega@beestrike.com", "VegaSpark", "US", "Mechanics specialist and freestyler."),
        ("player_kratos", "kratos@beestrike.com", "KratosPeak", "SE", "Team captain looking for scrims."),
        ("player_lyra", "lyra@beestrike.com", "LyraValkyrie", "NL", "Sentinel main and tournament veteran."),
        ("player_atlas", "atlas@beestrike.com", "AtlasWall", "TR", "Goalkeeper and site anchor."),
        ("player_nyx", "nyx@beestrike.com", "NyxShadow", "PL", "Lurker and clutch specialist."),
        ("player_sol", "sol@beestrike.com", "SolFlare", "ES", "Free agent actively seeking a squad."),
    ]
    players: list[int] = []
    for uname, email, gt, cc, bio in player_specs:
        cur.execute(
            """
            INSERT INTO users (username, email, password_hash, created_at)
            VALUES (%s, %s, %s, now() - INTERVAL '55 days')
            RETURNING user_id
            """,
            (uname, email, pw),
        )
        pid = cur.fetchone()["user_id"]
        players.append(pid)
        cur.execute(
            "INSERT INTO user_roles (user_id, role_id, granted_by, granted_at) VALUES (%s, 1, NULL, now() - INTERVAL '55 days')",
            (pid,),
        )
        cur.execute(
            "INSERT INTO player_profiles (user_id, gamertag, country_code, bio) VALUES (%s, %s, %s, %s)",
            (pid, gt, cc, bio),
        )
        tok = hashlib.sha256(secrets.token_bytes(32)).hexdigest()
        cur.execute(
            "INSERT INTO user_sessions (user_id, token_hash, user_agent) VALUES (%s, %s, %s)",
            (pid, tok, "BeeStrike Demo Client"),
        )

    # 1 deactivated historical user for admin panel demo
    cur.execute(
        """
        INSERT INTO users (username, email, password_hash, is_active, created_at, deactivated_at)
        VALUES ('retired_icarus', 'icarus@beestrike.com', %s, FALSE, now() - INTERVAL '50 days', now() - INTERVAL '10 days')
        RETURNING user_id
        """,
        (pw,),
    )
    retired_id = cur.fetchone()["user_id"]
    cur.execute(
        "INSERT INTO user_roles (user_id, role_id, granted_by, granted_at) VALUES (%s, 1, NULL, now() - INTERVAL '50 days')",
        (retired_id,),
    )
    cur.execute(
        "INSERT INTO player_profiles (user_id, gamertag, country_code, bio) VALUES (%s, 'IcarusFall', 'TR', 'Retired competitive player.')",
        (retired_id,),
    )

    print(
        f"  bootstrap_admins: {len(bootstrap_admins)}, organizers: {len(organizers)}, "
        f"active_players: {len(players)}, deactivated: 1"
    )
    return {
        "bootstrap_admin_id": bootstrap_admin_id,
        "organizers": organizers,
        "players": players,
        "retired_id": retired_id,
    }


# ---------------------------------------------------------------------------
# 2. Games, Teams, Rosters & Join Requests
# ---------------------------------------------------------------------------

def seed_teams(cur, ctx: dict) -> dict:
    games: dict[str, int] = {}
    game_defs = [
        ("Street Fighter 6", "Fighting", 1),
        ("Rocket League", "Sports", 3),
        ("Valorant", "Tactical FPS", 5),
        ("Counter-Strike 2", "Tactical FPS", 5),
    ]
    for name, genre, size in game_defs:
        cur.execute(
            """
            INSERT INTO games (name, genre, team_size, created_at)
            VALUES (%s, %s, %s, now() - INTERVAL '60 days')
            RETURNING game_id
            """,
            (name, genre, size),
        )
        games[name] = cur.fetchone()["game_id"]

    players = ctx["players"]
    retired_id = ctx["retired_id"]

    # --- 8 full 1v1 Street Fighter 6 teams (players[0..7]) ---
    sf_teams: list[int] = []
    sf_defs = [
        ("Team Olympus", "OLY"),
        ("Team Sparta", "SPR"),
        ("Team Athens", "ATH"),
        ("Team Troy", "TRY"),
        ("Team Corinth", "COR"),
        ("Team Thebes", "THE"),
        ("Team Argos", "ARG"),
        ("Team Delphi", "DEL"),
    ]
    for (name, tag), cap in zip(sf_defs, players[:8]):
        cur.execute(
            """
            INSERT INTO teams (game_id, name, tag, captain_id, created_at)
            VALUES (%s, %s, %s, %s, now() - INTERVAL '45 days')
            RETURNING team_id
            """,
            (games["Street Fighter 6"], name, tag, cap),
        )
        tid = cur.fetchone()["team_id"]
        sf_teams.append(tid)
        cur.execute(
            "INSERT INTO team_memberships (team_id, user_id, joined_at) VALUES (%s, %s, now() - INTERVAL '45 days')",
            (tid, cap),
        )

    # --- 4 full 3v3 Rocket League teams (players[0..11]) + 1 recruiting 2/3 team (players[12..13]) ---
    rl_teams: list[int] = []
    rl_defs = [
        ("ITU Hornets", "HORN", players[0:3]),
        ("Bosphorus Boost", "BST", players[3:6]),
        ("Anatolia Drift", "DRF", players[6:9]),
        ("Galata Strikers", "GLT", players[9:12]),
    ]
    for name, tag, members in rl_defs:
        cur.execute(
            """
            INSERT INTO teams (game_id, name, tag, captain_id, created_at)
            VALUES (%s, %s, %s, %s, now() - INTERVAL '40 days')
            RETURNING team_id
            """,
            (games["Rocket League"], name, tag, members[0]),
        )
        tid = cur.fetchone()["team_id"]
        rl_teams.append(tid)
        for uid in members:
            cur.execute(
                "INSERT INTO team_memberships (team_id, user_id, joined_at) VALUES (%s, %s, now() - INTERVAL '40 days')",
                (tid, uid),
            )

    # Recruiting 2/3 Rocket League squad (players[12], players[13])
    cur.execute(
        """
        INSERT INTO teams (game_id, name, tag, captain_id, created_at)
        VALUES (%s, 'Marmara Falcons', 'FLC', %s, now() - INTERVAL '25 days')
        RETURNING team_id
        """,
        (games["Rocket League"], players[12]),
    )
    recruiting_rl_id = cur.fetchone()["team_id"]
    for uid in (players[12], players[13]):
        cur.execute(
            "INSERT INTO team_memberships (team_id, user_id, joined_at) VALUES (%s, %s, now() - INTERVAL '25 days')",
            (recruiting_rl_id, uid),
        )
    # Pending join requests on Marmara Falcons:
    # 1) players[14] (SolFlare) -> eligible (can_accept = TRUE)
    # 2) players[1] (AresFrags) -> already in ITU Hornets (can_accept = FALSE -> auto-reject demo!)
    cur.execute(
        """
        INSERT INTO join_requests (team_id, user_id, message, status, created_at)
        VALUES
            (%s, %s, 'Grand Champ 2 aerial playmaker, available every evening!', 'pending', now() - INTERVAL '2 days'),
            (%s, %s, 'Interested in joining if a slot opens up.', 'pending', now() - INTERVAL '1 day')
        """,
        (recruiting_rl_id, players[14], recruiting_rl_id, players[1]),
    )

    # --- Valorant: 1 active recruiting 3/5 team + 1 disbanded historical team ---
    cur.execute(
        """
        INSERT INTO teams (game_id, name, tag, captain_id, created_at)
        VALUES (%s, 'Golden Horn', 'GHR', %s, now() - INTERVAL '35 days')
        RETURNING team_id
        """,
        (games["Valorant"], players[0]),
    )
    val_active_id = cur.fetchone()["team_id"]
    for uid in (players[0], players[4], players[11]):
        cur.execute(
            "INSERT INTO team_memberships (team_id, user_id, joined_at) VALUES (%s, %s, now() - INTERVAL '35 days')",
            (val_active_id, uid),
        )
    # Former member who was removed from Golden Horn (roster history demo)
    cur.execute(
        """
        INSERT INTO team_memberships (team_id, user_id, joined_at, left_at, leave_reason)
        VALUES (%s, %s, now() - INTERVAL '34 days', now() - INTERVAL '15 days', 'removed')
        """,
        (val_active_id, players[8]),
    )
    # Pending join request on Golden Horn
    cur.execute(
        """
        INSERT INTO join_requests (team_id, user_id, message, status, created_at)
        VALUES (%s, %s, 'Immortal controller/initiator main.', 'pending', now() - INTERVAL '12 hours')
        """,
        (val_active_id, players[14]),
    )

    # Disbanded Valorant squad
    cur.execute(
        """
        INSERT INTO teams (game_id, name, tag, captain_id, status, created_at, disbanded_at)
        VALUES (%s, 'Old Guard', 'OGD', %s, 'disbanded', now() - INTERVAL '48 days', now() - INTERVAL '12 days')
        RETURNING team_id
        """,
        (games["Valorant"], retired_id),
    )
    disbanded_id = cur.fetchone()["team_id"]
    cur.execute(
        """
        INSERT INTO team_memberships (team_id, user_id, joined_at, left_at, leave_reason)
        VALUES (%s, %s, now() - INTERVAL '48 days', now() - INTERVAL '12 days', 'team_disbanded')
        """,
        (disbanded_id, retired_id),
    )

    # --- Counter-Strike 2: 1 active recruiting 2/5 team ---
    cur.execute(
        """
        INSERT INTO teams (game_id, name, tag, captain_id, created_at)
        VALUES (%s, 'Istanbul Five', 'IST', %s, now() - INTERVAL '20 days')
        RETURNING team_id
        """,
        (games["Counter-Strike 2"], players[2]),
    )
    cs_team_id = cur.fetchone()["team_id"]
    for uid in (players[2], players[6]):
        cur.execute(
            "INSERT INTO team_memberships (team_id, user_id, joined_at) VALUES (%s, %s, now() - INTERVAL '20 days')",
            (cs_team_id, uid),
        )

    print(
        f"  games: {len(games)}, teams: {len(sf_teams) + len(rl_teams) + 4} "
        f"(incl. recruiting & disbanded), join_requests: 3"
    )
    return {
        "games": games,
        "sf_teams": sf_teams,
        "rl_teams": rl_teams,
        "recruiting_rl_id": recruiting_rl_id,
    }


# ---------------------------------------------------------------------------
# 3. Tournaments, Registrations, Brackets, Reports & Frozen Placements
# ---------------------------------------------------------------------------

def seed_tournaments_and_brackets(cur, ctx: dict, team_ctx: dict) -> None:
    org_alpha = ctx["organizers"]["org_alpha"]
    org_nova = ctx["organizers"]["org_nova"]
    players = ctx["players"]
    games = team_ctx["games"]
    sf_teams = team_ctx["sf_teams"]
    rl_teams = team_ctx["rl_teams"]
    today = datetime.date.today()

    # =========================================================================
    # T1: FINISHED — 8-team Street Fighter 6 Winter Championship (Bo3 / Bo5)
    # =========================================================================
    cur.execute(
        """
        INSERT INTO tournaments
            (game_id, organizer_id, name, description, status,
             start_date, end_date, max_teams, prize_pool, created_at)
        VALUES (%s, %s, %s, %s, 'ongoing', %s, %s, 8, %s, now() - INTERVAL '28 days')
        RETURNING tournament_id
        """,
        (
            games["Street Fighter 6"],
            org_alpha,
            "BeeStrike Winter Championship 2026",
            "Premier 8-player single-elimination fighting game championship with Bo3 playoffs and Bo5 Grand Final.",
            today - datetime.timedelta(days=20),
            today - datetime.timedelta(days=10),
            Decimal("1000.00"),
        ),
    )
    t1_id = cur.fetchone()["tournament_id"]
    for old_st, new_st, days_ago, note in [
        (None, "draft", 28, "Tournament created"),
        ("draft", "registration_open", 26, "Open qualifiers launched"),
        ("registration_open", "registration_closed", 21, "All 8 seeds locked"),
        ("registration_closed", "ongoing", 20, "Bracket live"),
    ]:
        cur.execute(
            """
            INSERT INTO tournament_status_history
                (tournament_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (%s, %s, %s, %s, now() - (%s || ' days')::INTERVAL, %s)
            """,
            (t1_id, old_st, new_st, org_alpha, days_ago, note),
        )

    for seed, tid in enumerate(sf_teams, start=1):
        cur.execute(
            """
            INSERT INTO registrations
                (tournament_id, team_id, status, seed, registered_at, decided_by, decided_at)
            VALUES (%s, %s, 'approved', %s, now() - INTERVAL '24 days', %s, now() - INTERVAL '23 days')
            """,
            (t1_id, tid, seed, org_alpha),
        )

    match_map, rounds = _build_bracket_rows(
        cur, t1_id, sf_teams, lambda r, tot: 5 if r == tot else 3
    )
    for r in range(1, rounds + 1):
        for m in range(1, 2 ** (rounds - r) + 1):
            mid = match_map[(r, m)]
            cur.execute(
                "SELECT team1_id, team2_id, next_match_id, next_slot, best_of FROM matches WHERE match_id = %s",
                (mid,),
            )
            match = cur.fetchone()
            winner_id = random.choice([match["team1_id"], match["team2_id"]])
            t1s, t2s = _bo_scores(match["best_of"], winner_id == match["team1_id"])
            days_ago = 12 + (rounds - r) * 2
            cur.execute(
                """
                UPDATE matches
                SET team1_score = %s, team2_score = %s, winner_team_id = %s,
                    status = 'completed', result_entered_by = %s,
                    scheduled_at = now() - (%s || ' days')::INTERVAL - INTERVAL '1 hour',
                    completed_at = now() - (%s || ' days')::INTERVAL
                WHERE match_id = %s
                """,
                (t1s, t2s, winner_id, org_alpha, days_ago, days_ago, mid),
            )
            if match["next_match_id"]:
                _advance_winner(cur, match["next_match_id"], match["next_slot"], winner_id)

    _record_placements(
        cur,
        t1_id,
        org_alpha,
        Decimal("1000.00"),
        finished_days_ago=10,
        note="Grand Final verified and championship prizes awarded.",
    )

    # =========================================================================
    # T2: ONGOING (LIVE) — 4-team Rocket League Spring Cup (SF1 done, SF2 conflict!)
    # =========================================================================
    cur.execute(
        """
        INSERT INTO tournaments
            (game_id, organizer_id, name, description, status,
             start_date, end_date, max_teams, prize_pool, created_at)
        VALUES (%s, %s, %s, %s, 'ongoing', %s, %s, 4, %s, now() - INTERVAL '10 days')
        RETURNING tournament_id
        """,
        (
            games["Rocket League"],
            org_alpha,
            "ITU Rocket League Spring Cup",
            "Live 3v3 single-elimination campus cup. Semifinals are Bo3 and the Grand Final is Bo5.",
            today - datetime.timedelta(days=2),
            today + datetime.timedelta(days=5),
            Decimal("600.00"),
        ),
    )
    t2_id = cur.fetchone()["tournament_id"]
    for old_st, new_st, days_ago, note in [
        (None, "draft", 10, "Tournament created"),
        ("draft", "registration_open", 8, "Team signups open"),
        ("registration_open", "registration_closed", 3, "4 squads confirmed"),
        ("registration_closed", "ongoing", 2, "Playoffs underway"),
    ]:
        cur.execute(
            """
            INSERT INTO tournament_status_history
                (tournament_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (%s, %s, %s, %s, now() - (%s || ' days')::INTERVAL, %s)
            """,
            (t2_id, old_st, new_st, org_alpha, days_ago, note),
        )

    for seed, tid in enumerate(rl_teams, start=1):
        cur.execute(
            """
            INSERT INTO registrations
                (tournament_id, team_id, status, seed, registered_at, decided_by, decided_at)
            VALUES (%s, %s, 'approved', %s, now() - INTERVAL '7 days', %s, now() - INTERVAL '6 days')
            """,
            (t2_id, tid, seed, org_alpha),
        )

    rl_map, _ = _build_bracket_rows(
        cur, t2_id, rl_teams, lambda r, tot: 5 if r == tot else 3
    )
    sf1_id = rl_map[(1, 1)]
    sf2_id = rl_map[(1, 2)]
    final_id = rl_map[(2, 1)]

    # Play Semifinal 1 (rl_teams[0] beats rl_teams[3], 2-1) + confirmed report
    cur.execute(
        """
        UPDATE matches
        SET team1_score = 2, team2_score = 1, winner_team_id = %s,
            status = 'completed', result_entered_by = %s,
            scheduled_at = now() - INTERVAL '1 day' - INTERVAL '1 hour',
            completed_at = now() - INTERVAL '1 day'
        WHERE match_id = %s
        """,
        (rl_teams[0], org_alpha, sf1_id),
    )
    _advance_winner(cur, final_id, 1, rl_teams[0])
    cur.execute(
        """
        INSERT INTO result_reports
            (match_id, reported_by, reporting_team_id, team1_score, team2_score,
             winner_team_id, status, created_at, reviewed_by, reviewed_at)
        VALUES (%s, %s, %s, 2, 1, %s, 'confirmed',
                now() - INTERVAL '1 day' - INTERVAL '20 minutes',
                %s, now() - INTERVAL '1 day')
        """,
        (sf1_id, players[0], rl_teams[0], rl_teams[0], org_alpha),
    )

    # Schedule Semifinal 2 (rl_teams[1] vs rl_teams[2]) + 2 CONFLICTING PENDING REPORTS!
    cur.execute(
        """
        UPDATE matches
        SET status = 'scheduled',
            scheduled_at = now() + INTERVAL '6 hours'
        WHERE match_id = %s
        """,
        (sf2_id,),
    )
    # rl_teams[1] captain = players[3], rl_teams[2] captain = players[6]
    cur.execute(
        """
        INSERT INTO result_reports
            (match_id, reported_by, reporting_team_id, team1_score, team2_score,
             winner_team_id, status, created_at)
        VALUES
            (%s, %s, %s, 2, 0, %s, 'pending', now() - INTERVAL '40 minutes'),
            (%s, %s, %s, 1, 2, %s, 'pending', now() - INTERVAL '25 minutes')
        """,
        (
            sf2_id, players[3], rl_teams[1], rl_teams[1],
            sf2_id, players[6], rl_teams[2], rl_teams[2],
        ),
    )

    # Schedule Grand Final for tomorrow
    cur.execute(
        """
        UPDATE matches
        SET status = 'scheduled',
            scheduled_at = now() + INTERVAL '2 days'
        WHERE match_id = %s
        """,
        (final_id,),
    )

    # =========================================================================
    # T3: REGISTRATION_CLOSED — 3-team SF6 Invitational with Round 1 Bye!
    # =========================================================================
    cur.execute(
        """
        INSERT INTO tournaments
            (game_id, organizer_id, name, description, status,
             start_date, end_date, max_teams, prize_pool, created_at)
        VALUES (%s, %s, %s, %s, 'registration_closed', %s, %s, 4, %s, now() - INTERVAL '6 days')
        RETURNING tournament_id
        """,
        (
            games["Street Fighter 6"],
            org_alpha,
            "Anatolia Duel Invitational",
            "3-player seeded bracket demonstrating Round 1 Bye auto-advancement before launch.",
            today + datetime.timedelta(days=1),
            today + datetime.timedelta(days=4),
            Decimal("300.00"),
        ),
    )
    t3_id = cur.fetchone()["tournament_id"]
    for old_st, new_st, days_ago, note in [
        (None, "draft", 6, "Tournament created"),
        ("draft", "registration_open", 5, "Registrations open"),
        ("registration_open", "registration_closed", 1, "Bracket generated, awaiting kickoff"),
    ]:
        cur.execute(
            """
            INSERT INTO tournament_status_history
                (tournament_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (%s, %s, %s, %s, now() - (%s || ' days')::INTERVAL, %s)
            """,
            (t3_id, old_st, new_st, org_alpha, days_ago, note),
        )

    for idx, tid in enumerate(sf_teams[:3], start=1):
        seed_val = idx if idx <= 2 else None
        cur.execute(
            """
            INSERT INTO registrations
                (tournament_id, team_id, status, seed, registered_at, decided_by, decided_at)
            VALUES (%s, %s, 'approved', %s, now() - INTERVAL '4 days', %s, now() - INTERVAL '3 days')
            """,
            (t3_id, tid, seed_val, org_alpha),
        )
    t3_map, _ = _build_bracket_rows(cur, t3_id, sf_teams[:3], lambda r, tot: 3)
    cur.execute(
        "UPDATE matches SET status = 'scheduled', scheduled_at = now() + INTERVAL '30 hours' WHERE match_id = %s",
        (t3_map[(1, 2)],),
    )

    # =========================================================================
    # T4: REGISTRATION_OPEN — SF6 Open Qualifiers (pending, approved, rejected, withdrawn!)
    # =========================================================================
    cur.execute(
        """
        INSERT INTO tournaments
            (game_id, organizer_id, name, description, status,
             start_date, end_date, max_teams, prize_pool, created_at)
        VALUES (%s, %s, %s, %s, 'registration_open', %s, %s, 8, %s, now() - INTERVAL '4 days')
        RETURNING tournament_id
        """,
        (
            games["Street Fighter 6"],
            org_alpha,
            "BeeStrike Open Qualifiers",
            "Open community qualifiers! Captains of full SF6 squads can apply right now.",
            today + datetime.timedelta(days=7),
            today + datetime.timedelta(days=10),
            Decimal("500.00"),
        ),
    )
    t4_id = cur.fetchone()["tournament_id"]
    for old_st, new_st, days_ago, note in [
        (None, "draft", 4, "Tournament created"),
        ("draft", "registration_open", 3, "Open for all eligible teams"),
    ]:
        cur.execute(
            """
            INSERT INTO tournament_status_history
                (tournament_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (%s, %s, %s, %s, now() - (%s || ' days')::INTERVAL, %s)
            """,
            (t4_id, old_st, new_st, org_alpha, days_ago, note),
        )

    # 2 approved, 2 pending, 1 rejected, 1 withdrawn (decided_by/at NULL per BS-010); teams[6..7] eligible!
    cur.execute(
        """
        INSERT INTO registrations
            (tournament_id, team_id, status, seed, registered_at, decided_by, decided_at)
        VALUES
            (%s, %s, 'approved', 1, now() - INTERVAL '3 days', %s, now() - INTERVAL '2 days'),
            (%s, %s, 'approved', 2, now() - INTERVAL '3 days', %s, now() - INTERVAL '2 days'),
            (%s, %s, 'pending',  NULL, now() - INTERVAL '1 day', NULL, NULL),
            (%s, %s, 'pending',  NULL, now() - INTERVAL '18 hours', NULL, NULL),
            (%s, %s, 'rejected', NULL, now() - INTERVAL '2 days', %s, now() - INTERVAL '1 day'),
            (%s, %s, 'withdrawn', NULL, now() - INTERVAL '2 days', NULL, NULL)
        """,
        (
            t4_id, sf_teams[0], org_alpha,
            t4_id, sf_teams[1], org_alpha,
            t4_id, sf_teams[2],
            t4_id, sf_teams[3],
            t4_id, sf_teams[4], org_alpha,
            t4_id, sf_teams[5],
        ),
    )

    # =========================================================================
    # T5: DRAFT — Valorant Campus Masters (hosted by org_nova)
    # =========================================================================
    cur.execute(
        """
        INSERT INTO tournaments
            (game_id, organizer_id, name, description, status,
             start_date, end_date, max_teams, prize_pool, created_at)
        VALUES (%s, %s, %s, %s, 'draft', %s, %s, 8, %s, now() - INTERVAL '2 days')
        RETURNING tournament_id
        """,
        (
            games["Valorant"],
            org_nova,
            "Valorant Campus Masters 2026",
            "Upcoming 5v5 tactical showcase currently in draft planning.",
            today + datetime.timedelta(days=20),
            today + datetime.timedelta(days=24),
            Decimal("1500.00"),
        ),
    )
    t5_id = cur.fetchone()["tournament_id"]
    cur.execute(
        """
        INSERT INTO tournament_status_history
            (tournament_id, old_status, new_status, changed_by, changed_at, note)
        VALUES (%s, NULL, 'draft', %s, now() - INTERVAL '2 days', 'Tournament created')
        """,
        (t5_id, org_nova),
    )

    # =========================================================================
    # T6: CANCELLED — Historical cancelled event for Tournament Archive
    # =========================================================================
    cur.execute(
        """
        INSERT INTO tournaments
            (game_id, organizer_id, name, description, status,
             start_date, end_date, max_teams, prize_pool, created_at)
        VALUES (%s, %s, %s, %s, 'cancelled', %s, %s, 4, %s, now() - INTERVAL '35 days')
        RETURNING tournament_id
        """,
        (
            games["Street Fighter 6"],
            org_nova,
            "Autumn Exhibition Cup",
            "Pre-season exhibition merged into the Winter Championship.",
            today - datetime.timedelta(days=30),
            today - datetime.timedelta(days=29),
            Decimal("250.00"),
        ),
    )
    t6_id = cur.fetchone()["tournament_id"]
    for old_st, new_st, days_ago, note in [
        (None, "draft", 35, "Tournament created"),
        ("draft", "registration_open", 33, "Exhibition signups opened"),
        ("registration_open", "cancelled", 31, "Merged into BeeStrike Winter Championship 2026."),
    ]:
        cur.execute(
            """
            INSERT INTO tournament_status_history
                (tournament_id, old_status, new_status, changed_by, changed_at, note)
            VALUES (%s, %s, %s, %s, now() - (%s || ' days')::INTERVAL, %s)
            """,
            (t6_id, old_st, new_st, org_nova, days_ago, note),
        )

    print(
        "  tournaments: 6 (1 finished, 1 ongoing w/ conflicting reports, "
        "1 registration_closed w/ bye, 1 registration_open, 1 draft, 1 cancelled)"
    )


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> None:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            print("→ seed_users …")
            ctx = seed_users(conn, cur)
            print("→ seed_teams …")
            team_ctx = seed_teams(cur, ctx)
            print("→ seed_tournaments_and_brackets …")
            seed_tournaments_and_brackets(cur, ctx, team_ctx)
        conn.commit()

    print("\nSeed complete! Demo accounts (all default password: Test1234!):")
    for adm in Config.ADMINS:
        print(f"  [Bootstrap Admin] {adm['username']} / {adm['password']}")
    print("  [Organizer]       org_alpha / Test1234!  (owns live, closed, open & finished events)")
    print("  [Organizer]       org_nova  / Test1234!  (owns draft & cancelled events)")
    print("  [Captain - Live]  player_hermes / Test1234!  (Bosphorus Boost in live Rocket League Cup)")
    print("  [Captain - Open]  player_hades & player_artemis / Test1234! (eligible for SF6 Open Qualifiers)")
    print("  [Free Agent]      player_sol / Test1234!     (pending join requests on recruiting squads)")


if __name__ == "__main__":
    main()
