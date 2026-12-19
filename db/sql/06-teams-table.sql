CREATE TABLE teams (
    team_id      INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    game_id      INTEGER     NOT NULL REFERENCES games (game_id) ON DELETE RESTRICT,
    name         VARCHAR(60) NOT NULL,
    tag          VARCHAR(6)  NOT NULL CHECK (char_length(tag) BETWEEN 2 AND 6),
    captain_id   INTEGER     NOT NULL REFERENCES users (user_id),
    status       VARCHAR(10) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disbanded')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    disbanded_at TIMESTAMPTZ,
    CHECK ((status = 'disbanded') = (disbanded_at IS NOT NULL))
);
CREATE UNIQUE INDEX teams_active_game_name_lower_key ON teams (game_id, LOWER(name)) WHERE status = 'active';
CREATE UNIQUE INDEX teams_active_game_tag_lower_key  ON teams (game_id, LOWER(tag))  WHERE status = 'active';
CREATE INDEX teams_captain_id_idx ON teams (captain_id);