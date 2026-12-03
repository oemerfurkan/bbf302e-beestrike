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
