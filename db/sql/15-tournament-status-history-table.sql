CREATE TABLE tournament_status_history (
    history_id    INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tournament_id INTEGER     NOT NULL REFERENCES tournaments (tournament_id),
    old_status    VARCHAR(20)
                  CHECK (old_status IS NULL OR old_status IN ('draft', 'registration_open', 'registration_closed', 'ongoing', 'finished', 'cancelled')),
    new_status    VARCHAR(20) NOT NULL
                  CHECK (new_status IN ('draft', 'registration_open', 'registration_closed', 'ongoing', 'finished', 'cancelled')),
    changed_by    INTEGER     NOT NULL REFERENCES users (user_id),
    changed_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    note          VARCHAR(300),
    CHECK (old_status IS DISTINCT FROM new_status)
);
CREATE INDEX tournament_status_history_tournament_id_idx ON tournament_status_history (tournament_id);
