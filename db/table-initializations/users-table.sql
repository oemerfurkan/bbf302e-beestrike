CREATE TABLE users (
    user_id        INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username       VARCHAR(30)  NOT NULL CHECK (char_length(username) >= 3),
    email          VARCHAR(254) NOT NULL CHECK (email LIKE '%_@_%'),
    password_hash  VARCHAR(255) NOT NULL,
    is_active      BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT now(),
    deactivated_at TIMESTAMPTZ,
    CHECK (is_active = (deactivated_at IS NULL))
);
CREATE UNIQUE INDEX users_username_lower_key ON users (LOWER(username));
CREATE UNIQUE INDEX users_email_lower_key    ON users (LOWER(email));
