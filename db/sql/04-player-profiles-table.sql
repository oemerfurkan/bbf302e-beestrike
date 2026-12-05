CREATE TABLE player_profiles (
    user_id      INTEGER     PRIMARY KEY REFERENCES users (user_id),
    gamertag     VARCHAR(30) NOT NULL UNIQUE,
    country_code CHAR(2)     CHECK (country_code ~ '^[A-Z]{2}$'),
    birth_date   DATE        CHECK (birth_date < CURRENT_DATE),
    bio          VARCHAR(500),
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
