CREATE TABLE team_memberships (
    membership_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    team_id       INTEGER     NOT NULL REFERENCES teams (team_id),
    user_id       INTEGER     NOT NULL REFERENCES users (user_id),
    joined_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    left_at       TIMESTAMPTZ CHECK (left_at IS NULL OR left_at >= joined_at),
    leave_reason  VARCHAR(20) CHECK (leave_reason IN ('removed', 'team_disbanded')),
    CHECK ((left_at IS NULL) = (leave_reason IS NULL))
);
-- A player is an active member of the same team at most once; old rows are roster history.
CREATE UNIQUE INDEX team_memberships_active_key ON team_memberships (team_id, user_id) WHERE left_at IS NULL;
CREATE INDEX team_memberships_user_id_idx ON team_memberships (user_id);
