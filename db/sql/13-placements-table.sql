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
