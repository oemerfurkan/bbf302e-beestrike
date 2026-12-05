CREATE TABLE join_requests (
    request_id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    team_id    INTEGER     NOT NULL REFERENCES teams (team_id),
    user_id    INTEGER     NOT NULL REFERENCES users (user_id),
    message    VARCHAR(300),
    status     VARCHAR(10) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'rejected')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_by INTEGER     REFERENCES users (user_id),
    decided_at TIMESTAMPTZ,
    CHECK ((status = 'pending') = (decided_at IS NULL))
);
-- No duplicate open requests to the same team.
CREATE UNIQUE INDEX join_requests_pending_key ON join_requests (team_id, user_id) WHERE status = 'pending';
CREATE INDEX join_requests_user_id_idx ON join_requests (user_id);
