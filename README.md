# BeeStrike: Esports Tournament Management Platform

Term project for BBF 302E Database Systems (Fall 2026, ITU).

A web application for organizing amateur esports tournaments. Organizers create
single-elimination tournaments, approve team registrations, generate brackets,
schedule matches and record results. Players build teams and register for
tournaments. Visitors can browse tournaments, brackets, rankings and statistics.

## Tech stack

- Python 3.10+ and Flask with Jinja2 templates
- PostgreSQL, accessed with psycopg 3 and raw SQL (no ORM)
- Tailwind CSS for styling

## Setup

1. Install the requirements:
   ```
   python -m venv .venv
   source .venv/bin/activate        # Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```
2. Create the database and load the schema:
   ```
   createdb beestrike
   psql -d beestrike -f db/table-initializations/schema.sql
   ```
3. Copy `.env.example` to `.env` and set `DATABASE_URL` and `SECRET_KEY`.
4. Load the sample data:
   ```
   python db/seed.py
   ```
5. Start the app:
   ```
   flask --app run run --debug
   ```

To reset the database during development, run `psql -d beestrike -f db/drop.sql`
and repeat steps 2 and 4.

## Project structure

```
app/
  __init__.py          application factory, registers the blueprints
  db.py                database connection and raw SQL helpers
  blueprints/
    users/             accounts, roles, sessions, profiles
    teams/             games, teams, rosters, join requests
    tournaments/       tournaments, registrations, seeds
    matches/           brackets, scheduling, results, reports
    stats/             placements, rankings, statistics, history
  templates/           Jinja2 templates
db/
  table-initializations/
    schema.sql         all tables, constraints and indexes (plus per-table SQL files)
  crud-*.sql           standalone raw SQL CRUD & complex query demonstrations
  drop.sql             drops all tables (development only)
  seed.py              sample data generator
docs/
  er_diagram.png       ER diagram from Milestone 2
config.py              configuration read from .env
run.py                 entry point
```

## Team

| Member | Area | Tables |
| --- | --- | --- |
| Ömer Furkan Yürük (team leader) | Users and authentication | users, roles, user_roles, user_sessions, player_profiles |
| Doğukan Duran | Teams and games | games, teams, team_memberships, join_requests |
| Mehmet Raşit Arda | Tournaments and registration | tournaments, registrations |
| Muhammet Ahmet Saydam | Matches and brackets | matches, result_reports |
| Emre Erbekin | Statistics, rankings and history | placements, tournament_status_history |

## Working rules

- Everyone commits their own work from their own GitHub account.
- Work on a branch for your area and open a pull request into `main`.
- Write commit messages that say what changed.
- All SQL is raw and parameterized. Never build SQL from user input with string
  formatting, and never put SQL in templates.
- Never commit `.env` or passwords.
