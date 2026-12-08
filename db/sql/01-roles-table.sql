CREATE TABLE roles (
    role_id     SMALLINT     PRIMARY KEY,
    role_name   VARCHAR(20)  NOT NULL UNIQUE CHECK (role_name IN ('player', 'organizer', 'admin')),
    description VARCHAR(200)
);

INSERT INTO roles (role_id, role_name, description) VALUES
    (1, 'player',    'Default role of every registered account'),
    (2, 'organizer', 'Can create and manage tournaments'),
    (3, 'admin',     'Manages users, roles and the game catalog');
