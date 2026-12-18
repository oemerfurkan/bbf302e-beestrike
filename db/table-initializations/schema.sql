-- BeeStrike: Esports Tournament Management Platform
-- BBF 302E Database Systems, Fall 2026
-- PostgreSQL schema (16 tables). Decomposed placements into placement_tiers + placements (BCNF).
-- Run with: psql -d beestrike -f db/schema.sql

BEGIN;

-- ---------------------------------------------------------------
-- Users and authentication (Ömer Furkan Yürük)
-- ---------------------------------------------------------------

CREATE TABLE users (
    user_id        INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username       VARCHAR(30)  NOT NULL CHECK (char_length(username) >= 3),
    email          VARCHAR(254) NOT NULL CHECK (email LIKE '%_@_%'),
    password_hash  VARCHAR(255) NOT NULL,
    is_active      BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    deactivated_at TIMESTAMPTZ,
    CHECK (is_active = (deactivated_at IS NULL))
);
CREATE UNIQUE INDEX users_username_lower_key ON users (LOWER(username));
CREATE UNIQUE INDEX users_email_lower_key    ON users (LOWER(email));

CREATE TABLE roles (
    role_id     SMALLINT     PRIMARY KEY,
    role_name   VARCHAR(20)  NOT NULL UNIQUE CHECK (role_name IN ('player', 'organizer', 'admin')),
    description VARCHAR(200)
);

CREATE TABLE user_roles (
    user_id    INTEGER     NOT NULL REFERENCES users (user_id),
    role_id    SMALLINT    NOT NULL REFERENCES roles (role_id),
    granted_by INTEGER     REFERENCES users (user_id),
    granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, role_id)
);

CREATE TABLE user_sessions (
    session_id   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id      INTEGER     NOT NULL REFERENCES users (user_id),
    token_hash   CHAR(64)    NOT NULL UNIQUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now() CHECK (last_seen_at >= created_at),
    ended_at     TIMESTAMPTZ CHECK (ended_at IS NULL OR ended_at >= created_at),
    end_reason   VARCHAR(20) CHECK (end_reason IN ('logout', 'expired', 'deactivated', 'password_changed')),
    ip_address   INET,
    user_agent   VARCHAR(255),
    CHECK ((ended_at IS NULL) = (end_reason IS NULL))
);
CREATE INDEX user_sessions_user_id_idx ON user_sessions (user_id);

CREATE TABLE player_profiles (
    user_id      INTEGER     PRIMARY KEY REFERENCES users (user_id),
    gamertag     VARCHAR(30) NOT NULL UNIQUE,
    country_code CHAR(2)     CHECK (country_code ~ '^[A-Z]{2}$'),
    birth_date   DATE        CHECK (birth_date < CURRENT_DATE),
    bio          VARCHAR(500),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------
-- Teams and games (Doğukan Duran)
-- ---------------------------------------------------------------

CREATE TABLE games (
    game_id    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       VARCHAR(80) NOT NULL UNIQUE,
    genre      VARCHAR(40),
    team_size  SMALLINT    NOT NULL CHECK (team_size BETWEEN 1 AND 10),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE teams (
    team_id      INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    game_id      INTEGER     NOT NULL REFERENCES games (game_id) ON DELETE RESTRICT,
    name         VARCHAR(60) NOT NULL,
    tag          VARCHAR(6)  NOT NULL CHECK (char_length(tag) BETWEEN 2 AND 6),
    captain_id   INTEGER     NOT NULL REFERENCES users (user_id),
    status       VARCHAR(10) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disbanded')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    disbanded_at TIMESTAMPTZ,
    UNIQUE (game_id, name),
    UNIQUE (game_id, tag),
    CHECK ((status = 'disbanded') = (disbanded_at IS NOT NULL))
);
CREATE INDEX teams_captain_id_idx ON teams (captain_id);

CREATE TABLE team_memberships (
    membership_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    team_id       INTEGER     NOT NULL REFERENCES teams (team_id),
    user_id       INTEGER     NOT NULL REFERENCES users (user_id),
    joined_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    left_at       TIMESTAMPTZ CHECK (left_at IS NULL OR left_at > joined_at),
    leave_reason  VARCHAR(20) CHECK (leave_reason IN ('removed', 'team_disbanded')),
    CHECK ((left_at IS NULL) = (leave_reason IS NULL))
);
-- A player is an active member of the same team at most once; old rows are roster history.
CREATE UNIQUE INDEX team_memberships_active_key ON team_memberships (team_id, user_id) WHERE left_at IS NULL;
CREATE INDEX team_memberships_user_id_idx ON team_memberships (user_id);

CREATE TABLE join_requests (
    request_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    team_id    INTEGER     NOT NULL REFERENCES teams (team_id),
    user_id    INTEGER     NOT NULL REFERENCES users (user_id),
    message    VARCHAR(300),
    status     VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_by INTEGER     REFERENCES users (user_id),
    decided_at TIMESTAMPTZ,
    CHECK ((status = 'pending') = (decided_at IS NULL))
);
-- No duplicate open requests to the same team.
CREATE UNIQUE INDEX join_requests_pending_key ON join_requests (team_id, user_id) WHERE status = 'pending';
CREATE INDEX join_requests_user_id_idx ON join_requests (user_id);

-- ---------------------------------------------------------------
-- Tournaments and registration (Mehmet Raşit Arda)
-- ---------------------------------------------------------------

CREATE TABLE tournaments (
    tournament_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    game_id       INTEGER       NOT NULL REFERENCES games (game_id) ON DELETE RESTRICT,
    organizer_id  INTEGER       NOT NULL REFERENCES users (user_id),
    name          VARCHAR(120)  NOT NULL,
    description   VARCHAR(1000),
    status        VARCHAR(20)   NOT NULL DEFAULT 'draft'
                  CHECK (status IN ('draft', 'registration_open', 'registration_closed', 'ongoing', 'finished', 'cancelled')),
    start_date    DATE          NOT NULL,
    end_date      DATE          NOT NULL,
    max_teams     SMALLINT      NOT NULL CHECK (max_teams >= 2),
    prize_pool    NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (prize_pool >= 0),
    created_at    TIMESTAMPTZ   NOT NULL DEFAULT now(),
    CHECK (end_date >= start_date)
);
CREATE INDEX tournaments_game_id_idx      ON tournaments (game_id);
CREATE INDEX tournaments_organizer_id_idx ON tournaments (organizer_id);

CREATE TABLE registrations (
    registration_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tournament_id   INTEGER     NOT NULL REFERENCES tournaments (tournament_id),
    team_id         INTEGER     NOT NULL REFERENCES teams (team_id),
    status          VARCHAR(10) NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'approved', 'rejected', 'withdrawn')),
    seed            SMALLINT    CHECK (seed >= 1),
    registered_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_by      INTEGER     REFERENCES users (user_id),
    decided_at      TIMESTAMPTZ,
    UNIQUE (tournament_id, team_id),
    UNIQUE (tournament_id, seed),
    CHECK (seed IS NULL OR status = 'approved')
);
CREATE INDEX registrations_team_id_idx ON registrations (team_id);

-- ---------------------------------------------------------------
-- Matches and brackets (Muhammet Ahmet Saydam)
-- ---------------------------------------------------------------

CREATE TABLE matches (
    match_id          INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tournament_id     INTEGER     NOT NULL REFERENCES tournaments (tournament_id),
    round_no          SMALLINT    NOT NULL CHECK (round_no >= 1),
    match_no          SMALLINT    NOT NULL CHECK (match_no >= 1),
    team1_id          INTEGER     REFERENCES teams (team_id),
    team2_id          INTEGER     REFERENCES teams (team_id),
    team1_score       SMALLINT    CHECK (team1_score >= 0),
    team2_score       SMALLINT    CHECK (team2_score >= 0),
    winner_team_id    INTEGER     REFERENCES teams (team_id),
    status            VARCHAR(10) NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending', 'scheduled', 'completed', 'bye')),
    scheduled_at      TIMESTAMPTZ,
    completed_at      TIMESTAMPTZ,
    result_entered_by INTEGER     REFERENCES users (user_id),
    next_match_id     INTEGER     REFERENCES matches (match_id),
    next_slot         SMALLINT    CHECK (next_slot IN (1, 2)),
    best_of           SMALLINT    NOT NULL DEFAULT 1 CHECK (best_of IN (1, 3, 5)),
    UNIQUE (tournament_id, round_no, match_no),
    UNIQUE (next_match_id, next_slot),
    CHECK (team1_id <> team2_id),
    CHECK (winner_team_id IN (team1_id, team2_id)),
    CHECK ((next_match_id IS NULL) = (next_slot IS NULL)),
    -- A completed match must have a winner with exactly ceil(best_of/2) wins.
    CHECK (status <> 'completed'
           OR (winner_team_id IS NOT NULL
               AND team1_score IS NOT NULL
               AND team2_score IS NOT NULL
               AND team1_score <> team2_score
               AND (   (winner_team_id = team1_id AND team1_score = (best_of + 1) / 2)
                    OR (winner_team_id = team2_id AND team2_score = (best_of + 1) / 2))))
);
CREATE INDEX matches_team1_id_idx ON matches (team1_id);
CREATE INDEX matches_team2_id_idx ON matches (team2_id);

CREATE TABLE result_reports (
    report_id         INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    match_id          INTEGER     NOT NULL REFERENCES matches (match_id) ON DELETE CASCADE,
    reported_by       INTEGER     NOT NULL REFERENCES users (user_id),
    reporting_team_id INTEGER     NOT NULL REFERENCES teams (team_id),
    team1_score       SMALLINT    NOT NULL CHECK (team1_score >= 0),
    team2_score       SMALLINT    NOT NULL CHECK (team2_score >= 0),
    winner_team_id    INTEGER     NOT NULL REFERENCES teams (team_id),
    status            VARCHAR(10) NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending', 'confirmed', 'rejected', 'closed')),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    reviewed_by       INTEGER     REFERENCES users (user_id),
    reviewed_at       TIMESTAMPTZ,
    CHECK (team1_score <> team2_score),
    CHECK ((status = 'pending') = (reviewed_at IS NULL))
);
-- At most one confirmed report per match, and one pending report per team per match.
CREATE UNIQUE INDEX result_reports_confirmed_key ON result_reports (match_id) WHERE status = 'confirmed';
CREATE UNIQUE INDEX result_reports_pending_key   ON result_reports (match_id, reporting_team_id) WHERE status = 'pending';

-- ---------------------------------------------------------------
-- Results history and statistics (Emre Erbekin)
-- ---------------------------------------------------------------

CREATE TABLE placement_tiers (
    tournament_id    INTEGER       NOT NULL REFERENCES tournaments (tournament_id),
    place_from       SMALLINT      NOT NULL CHECK (place_from >= 1),
    place_to         SMALLINT      NOT NULL,
    eliminated_round SMALLINT      CHECK (eliminated_round IS NULL OR eliminated_round >= 1),
    prize_amount     NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (prize_amount >= 0),
    PRIMARY KEY (tournament_id, place_from),
    UNIQUE (tournament_id, place_to),
    UNIQUE (tournament_id, eliminated_round),
    CHECK (place_to >= place_from),
    CHECK ((place_from = 1) = (eliminated_round IS NULL)),
    CHECK (place_from > 1 OR place_to = 1),
    CHECK (prize_amount = 0 OR place_from <= 3)
);

CREATE TABLE placements (
    tournament_id INTEGER     NOT NULL,
    team_id       INTEGER     NOT NULL REFERENCES teams (team_id),
    place_from    SMALLINT    NOT NULL,
    recorded_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (tournament_id, team_id),
    FOREIGN KEY (tournament_id, place_from)
        REFERENCES placement_tiers (tournament_id, place_from)
);
CREATE INDEX placements_team_id_idx ON placements (team_id);

CREATE TABLE tournament_status_history (
    history_id    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tournament_id INTEGER     NOT NULL REFERENCES tournaments (tournament_id),
    old_status    VARCHAR(20)
                  CHECK (old_status IS NULL OR old_status IN ('draft', 'registration_open', 'registration_closed', 'ongoing', 'finished', 'cancelled')),
    new_status    VARCHAR(20) NOT NULL
                  CHECK (new_status IN ('draft', 'registration_open', 'registration_closed', 'ongoing', 'finished', 'cancelled')),
    changed_by    INTEGER     NOT NULL REFERENCES users (user_id),
    changed_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    note          VARCHAR(300),
    CHECK (old_status IS DISTINCT FROM new_status)
);
CREATE INDEX tournament_status_history_tournament_id_idx ON tournament_status_history (tournament_id);

-- ---------------------------------------------------------------
-- Fixed lookup data
-- ---------------------------------------------------------------

INSERT INTO roles (role_id, role_name, description) VALUES
    (1, 'player',    'Default role of every registered account'),
    (2, 'organizer', 'Can create and manage tournaments'),
    (3, 'admin',     'Manages users, roles and the game catalog');

COMMIT;
