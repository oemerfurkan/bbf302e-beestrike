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
    CHECK (next_match_id IS DISTINCT FROM match_id),
    -- A completed match must have both teams, a winner with exactly ceil(best_of/2) wins,
    -- and a loser with strictly fewer wins (0 .. ceil(best_of/2) - 1).
    CHECK (status <> 'completed'
           OR (team1_id IS NOT NULL
               AND team2_id IS NOT NULL
               AND winner_team_id IS NOT NULL
               AND team1_score IS NOT NULL
               AND team2_score IS NOT NULL
               AND (   (winner_team_id = team1_id
                        AND team1_score = (best_of + 1) / 2
                        AND team2_score < team1_score)
                    OR (winner_team_id = team2_id
                        AND team2_score = (best_of + 1) / 2
                        AND team1_score < team2_score))))
);
CREATE INDEX matches_team1_id_idx ON matches (team1_id);
CREATE INDEX matches_team2_id_idx ON matches (team2_id);
