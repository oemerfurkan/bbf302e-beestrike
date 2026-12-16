CREATE TABLE placements (
    tournament_id    INTEGER       NOT NULL REFERENCES tournaments (tournament_id),
    team_id          INTEGER       NOT NULL REFERENCES teams (team_id),
    place_from       SMALLINT      NOT NULL CHECK (place_from >= 1),
    place_to         SMALLINT      NOT NULL,
    eliminated_round SMALLINT      CHECK (eliminated_round IS NULL OR eliminated_round >= 1),
    prize_amount     NUMERIC(12,2) NOT NULL DEFAULT 0 CHECK (prize_amount >= 0),
    recorded_at      TIMESTAMPTZ   NOT NULL DEFAULT now(),
    PRIMARY KEY (tournament_id, team_id),
    CHECK (place_to >= place_from),
    CHECK ((place_from = 1) = (eliminated_round IS NULL)),
    CHECK (prize_amount = 0 OR place_from <= 3)
);
CREATE INDEX placements_team_id_idx ON placements (team_id);
