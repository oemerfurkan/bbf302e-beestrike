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
2. Create the database
   ```
   createdb beestrike
   ```
3. Copy `.env.example` to `.env` and set `DATABASE_URL`, `SECRET_KEY`, and `SQL_DIR` (`./db/sql`).
4. Apply the SQL files:
   ```bash
   python dbtool.py apply
   ```
5. Load the sample data:
   ```
   python db/seed.py
   ```
6. Start the app:
   ```
   flask --app run run --debug
   ```

To reset the database during development, run `python dbtool.py reset` (which executes
`db/sql/RESET.sql`) and repeat steps 4 and 5.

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
  sql/                 ordered table SQL files (00-.. to 14-..) and RESET.sql
  table-initializations/
    schema.sql         reference schema (all 15 tables, constraints and indexes)
  crud-*.sql           standalone raw SQL CRUD & complex query demonstrations
  seed.py              sample data generator
docs/
  er_diagram.png       ER diagram from Milestone 2
config.py              configuration read from .env
dbtool.py              CLI to apply ordered SQL files and reset the database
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
