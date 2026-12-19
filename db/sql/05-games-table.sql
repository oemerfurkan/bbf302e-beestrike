CREATE TABLE games (
    game_id    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name       VARCHAR(80) NOT NULL,
    genre      VARCHAR(40),
    team_size  SMALLINT    NOT NULL CHECK (team_size BETWEEN 1 AND 10),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX games_name_lower_key ON games (LOWER(name));