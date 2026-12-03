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
