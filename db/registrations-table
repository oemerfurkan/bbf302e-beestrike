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
