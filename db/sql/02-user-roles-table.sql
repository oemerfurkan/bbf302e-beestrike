CREATE TABLE user_roles (
    user_id    INTEGER     NOT NULL REFERENCES users (user_id),
    role_id    SMALLINT    NOT NULL REFERENCES roles (role_id),
    granted_by INTEGER     REFERENCES users (user_id),
    granted_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, role_id)
);
