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
