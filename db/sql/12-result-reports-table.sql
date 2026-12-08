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
