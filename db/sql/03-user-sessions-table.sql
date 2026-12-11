CREATE TABLE user_sessions (
    session_id   BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id      INTEGER     NOT NULL REFERENCES users (user_id),
    token_hash   CHAR(64)    NOT NULL UNIQUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now() CHECK (last_seen_at >= created_at),
    ended_at     TIMESTAMPTZ CHECK (ended_at IS NULL OR ended_at >= created_at),
    end_reason   VARCHAR(20) CHECK (end_reason IN ('logout', 'expired', 'deactivated', 'password_changed')),
    ip_address   INET,
    user_agent   VARCHAR(255),
    CHECK ((ended_at IS NULL) = (end_reason IS NULL))
);
CREATE INDEX user_sessions_user_id_idx ON user_sessions (user_id);
