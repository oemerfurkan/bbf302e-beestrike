"""Fills the database with generated sample data (Milestone 2, Section 7).

Usage:  python db/seed.py

Tables are filled in foreign key order. Each member adds the generator for
their own tables below. Target sizes follow NFR-13 (1,000 users, about 5,000 matches).
"""
import os
import random

import psycopg
from dotenv import load_dotenv
from faker import Faker

load_dotenv()
DATABASE_URL = os.environ.get(
    "DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/beestrike"
)

SEED = 302
fake = Faker()
Faker.seed(SEED)
random.seed(SEED)

# Planned row counts (roles are inserted by db/schema.sql).
TARGETS = {
    "users": 1000,
    "user_roles": 1045,
    "user_sessions": 3000,
    "player_profiles": 900,
    "games": 8,
    "teams": 400,
    "team_memberships": 2000,
    "join_requests": 2500,
    "tournaments": 340,
    "tournament_status_history": 1600,
    "registrations": 5500,
    "matches": 5000,
    "result_reports": 3000,
    "placements": 4800,
}


def seed_users(cur):            # Ömer Furkan Yürük: users, user_roles, user_sessions, player_profiles
    raise NotImplementedError


def seed_teams(cur):            # Doğukan Duran: games, teams, team_memberships, join_requests
    raise NotImplementedError


def seed_tournaments(cur):      # Mehmet Raşit Arda: tournaments, registrations
    raise NotImplementedError


def seed_matches(cur):          # Muhammet Ahmet Saydam: matches, result_reports
    raise NotImplementedError


def seed_results(cur):          # Emre Erbekin: placements, tournament_status_history
    raise NotImplementedError


STEPS = [seed_users, seed_teams, seed_tournaments, seed_matches, seed_results]


def main():
    with psycopg.connect(DATABASE_URL) as conn:
        with conn.cursor() as cur:
            for step in STEPS:
                try:
                    step(cur)
                except NotImplementedError:
                    print(f"skipped {step.__name__} (not implemented yet)")
                    continue
                print(f"done {step.__name__}")
        conn.commit()


if __name__ == "__main__":
    main()
