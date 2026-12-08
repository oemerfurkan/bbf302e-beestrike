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

## Architecture

BeeStrike separates its **System** core from the **Application** (HTTP/web) layer:

- `app/system/`: Completely Flask-free domain logic and raw parameterized SQL (`psycopg` 3).
  - `app/system/core/`: Shared domain exceptions (`errors.py`) and reusable entity guards (`guards.py`).
  - `app/system/<module>/`: One Python package per team member (`stats/` is implemented as the reference package; other modules are migrating into this layout). Every database function receives an explicit `psycopg.Connection`.
- `app/blueprints/<module>/`: Thin Flask HTTP/Jinja2 and RBAC layer (`routes.py`, or `api.py` + `views.py` as modules grow).

See [docs/architecture.md](docs/architecture.md) for full details and [docs/](docs/) for the authoritative module specifications (`users.md`, `teams.md`, `tournaments.md`, `matches.md`, `stats.md`).

## Project structure

```
app/
  __init__.py          application factory, registers the blueprints
  db.py                request-scoped psycopg 3 connection and helpers
  system/              Flask-free System core (domain rules + raw SQL)
    core/              shared domain errors (errors.py) and guards (guards.py)
    stats/             reference System package (types, placements, history, rankings, players, dashboard)
  blueprints/          HTTP / Jinja2 / RBAC layer per team member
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
tests/
  conftest.py          test DB safety guard, schema bootstrap, db_conn (rollback) & clean_db (TRUNCATE)
  factories.py         minimal raw-SQL entity factories
  unit/                offline unit & architecture tests (no database required)
  system/              PostgreSQL rollback-isolated System core tests per module
  blueprints/          Flask HTTP & RBAC integration tests per module
docs/
  architecture.md      code architecture and layer separation guide
  users.md             Users module specification (BS/FR)
  teams.md             Teams module specification (BS/FR)
  tournaments.md       Tournaments module specification (BS/FR)
  matches.md           Matches module specification (BS/FR)
  stats.md             Stats module specification (BS/FR)
  er_diagram.png       ER diagram from Milestone 2
config.py              configuration read from .env
dbtool.py              CLI to apply ordered SQL files and reset the database
pytest.ini             pytest configuration and test markers
run.py                 entry point
```

## Running tests

Tests use `pytest` and run against a dedicated test database (`TEST_DATABASE_URL`,
defaulting to `<DATABASE_URL>_test` such as `beestrike_test`). The test suite
refuses to run if the target database name does not contain `test`, creates the
test database if missing, and reloads the schema once per session.

```
pytest                     # full suite (unit + system + HTTP)
pytest tests/unit          # offline unit & architecture checks (no DB required)
pytest -m system           # System core DB tests only
pytest -m http             # Flask blueprint HTTP & RBAC tests only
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
- Keep `app/system/` completely Flask-free (pass an explicit `psycopg.Connection`
  and raise exceptions from `app/system/core/errors.py`).
- Never commit `.env` or passwords.
