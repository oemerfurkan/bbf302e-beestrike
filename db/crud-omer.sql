-- ============================================================================
-- CRUD Operations & Complex Queries - Ömer Furkan Yürük (150220314)
-- Responsible Tables: users, roles, user_roles, user_sessions, player_profiles
-- Requirements: docs/users.md (BS-001 to BS-019, FR-001 to FR-017)
--               Parameterized Python versions in app/system/users/
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. CREATE (INSERT)
-- ----------------------------------------------------------------------------

-- FR-01: Register a new user and grant the default 'player' role in one statement
-- (password_hash is produced by Werkzeug's salted hash function in the app).
WITH new_user AS (
    INSERT INTO users (username, email, password_hash)
    VALUES (
        'player_demo',
        'demo@beestrike.com',
        'scrypt:32768:8:1$demo_salt$demo_hash_placeholder'
    )
    RETURNING user_id, username, email, created_at
)
INSERT INTO user_roles (user_id, role_id, granted_by)
SELECT nu.user_id, r.role_id, NULL
FROM new_user nu
JOIN roles r ON r.role_name = 'player'
RETURNING user_id, role_id, granted_at;

-- FR-02: Open a login session (token_hash is the 64-char SHA-256 hex digest)
INSERT INTO user_sessions (user_id, token_hash, ip_address, user_agent)
SELECT u.user_id,
       repeat('a', 64),
       '127.0.0.1'::INET,
       'BeeStrikeDemoClient/1.0'
FROM users u
WHERE LOWER(u.username) = 'player_demo'
RETURNING session_id, user_id, created_at, last_seen_at;

-- FR-03: Create or edit a player's public profile (UPSERT)
INSERT INTO player_profiles (user_id, gamertag, country_code, birth_date, bio, updated_at)
SELECT u.user_id,
       'DemoClutch',
       'TR',
       DATE '2002-05-15',
       'Competitive amateur esports player.',
       now()
FROM users u
WHERE LOWER(u.username) = 'player_demo'
ON CONFLICT (user_id) DO UPDATE
SET gamertag     = EXCLUDED.gamertag,
    country_code = EXCLUDED.country_code,
    birth_date   = EXCLUDED.birth_date,
    bio          = EXCLUDED.bio,
    updated_at   = now()
RETURNING user_id, gamertag, country_code, birth_date, updated_at;

-- FR-05: Grant the 'organizer' role to a user (granted by admin_user)
INSERT INTO user_roles (user_id, role_id, granted_by)
SELECT target.user_id, r.role_id, adm.user_id
FROM users target
JOIN roles r ON r.role_name = 'organizer'
JOIN users adm ON LOWER(adm.username) = 'admin_user'
WHERE LOWER(target.username) = 'player_demo'
ON CONFLICT (user_id, role_id) DO NOTHING
RETURNING user_id, role_id, granted_by, granted_at;


-- ----------------------------------------------------------------------------
-- 2. READ (SELECT) & COMPLEX QUERIES (Q-01, Q-02, Q-03)
-- ----------------------------------------------------------------------------

-- FR-03: Read a player's public profile
SELECT pp.user_id,
       u.username,
       pp.gamertag,
       pp.country_code,
       pp.birth_date,
       pp.bio,
       pp.updated_at
FROM player_profiles pp
JOIN users u ON u.user_id = pp.user_id
WHERE LOWER(u.username) = 'player_demo';

-- FR-06: List a user's currently active sessions (NFR-02: 30-minute timeout)
SELECT s.session_id,
       s.user_id,
       s.created_at,
       s.last_seen_at,
       s.ip_address,
       s.user_agent
FROM user_sessions s
JOIN users u ON u.user_id = s.user_id
WHERE LOWER(u.username) = 'player_demo'
  AND s.ended_at IS NULL
  AND s.last_seen_at >= now() - INTERVAL '30 minutes'
ORDER BY s.last_seen_at DESC;

-- Q-01 (FR-04): Admin user list with roles, active sessions, and active teams
SELECT u.user_id,
       u.username,
       u.email,
       u.is_active,
       u.created_at,
       u.deactivated_at,
       COALESCE(
           STRING_AGG(DISTINCT r.role_name, ', ' ORDER BY r.role_name),
           ''
       ) AS roles,
       COUNT(DISTINCT s.session_id) FILTER (
           WHERE s.ended_at IS NULL
             AND s.last_seen_at >= now() - INTERVAL '30 minutes'
       ) AS active_session_count,
       COUNT(DISTINCT tm.team_id) FILTER (
           WHERE tm.left_at IS NULL
       ) AS active_team_count
FROM users u
LEFT JOIN user_roles ur ON ur.user_id = u.user_id
LEFT JOIN roles r ON r.role_id = ur.role_id
LEFT JOIN user_sessions s ON s.user_id = u.user_id
LEFT JOIN team_memberships tm ON tm.user_id = u.user_id
WHERE u.is_active = TRUE
  AND (u.username ILIKE '%player%' OR u.email ILIKE '%beestrike%')
GROUP BY u.user_id, u.username, u.email, u.is_active,
         u.created_at, u.deactivated_at
ORDER BY u.created_at DESC, u.user_id ASC;

-- Q-02 (FR-04, FR-05): Organizers blocked from deactivation / role revocation
-- (organizers with unfinished tournaments, plus scalar subquery for active admins)
SELECT u.user_id,
       u.username,
       u.email,
       u.is_active,
       COUNT(t.tournament_id) AS unfinished_tournaments,
       (
           SELECT COUNT(*)
           FROM users u_adm
           JOIN user_roles ur_adm ON ur_adm.user_id = u_adm.user_id
           JOIN roles r_adm ON r_adm.role_id = ur_adm.role_id
           WHERE u_adm.is_active = TRUE
             AND r_adm.role_name = 'admin'
       ) AS active_admin_count
FROM users u
JOIN user_roles ur ON ur.user_id = u.user_id
JOIN roles r ON r.role_id = ur.role_id AND r.role_name = 'organizer'
JOIN tournaments t
  ON t.organizer_id = u.user_id
 AND t.status NOT IN ('finished', 'cancelled')
GROUP BY u.user_id, u.username, u.email, u.is_active
HAVING COUNT(t.tournament_id) > 0
ORDER BY unfinished_tournaments DESC, u.username ASC;

-- Q-03 (FR-07): A player's own unified activity (teams, registrations, matches)
SELECT 'team_membership' AS activity_type,
       tm.joined_at AS activity_at,
       g.name AS game_name,
       t.team_id,
       t.name AS team_name,
       t.tag AS team_tag,
       NULL::INTEGER AS tournament_id,
       NULL::VARCHAR(120) AS tournament_name,
       NULL::INTEGER AS match_id,
       CASE
           WHEN tm.left_at IS NULL THEN 'active'
           ELSE COALESCE(tm.leave_reason, 'left')
       END AS status,
       CASE
           WHEN t.captain_id = tm.user_id AND tm.left_at IS NULL THEN 'captain'
           ELSE 'member'
       END AS details
FROM team_memberships tm
JOIN teams t ON t.team_id = tm.team_id
JOIN games g ON g.game_id = t.game_id
JOIN users u ON u.user_id = tm.user_id
WHERE LOWER(u.username) = 'player_zeus'

UNION ALL

SELECT 'registration' AS activity_type,
       reg.registered_at AS activity_at,
       g.name AS game_name,
       t.team_id,
       t.name AS team_name,
       t.tag AS team_tag,
       tr.tournament_id,
       tr.name AS tournament_name,
       NULL::INTEGER AS match_id,
       reg.status AS status,
       CASE
           WHEN reg.seed IS NOT NULL THEN 'seed #' || reg.seed::TEXT
           ELSE NULL
       END AS details
FROM team_memberships tm
JOIN teams t ON t.team_id = tm.team_id
JOIN games g ON g.game_id = t.game_id
JOIN registrations reg ON reg.team_id = t.team_id
JOIN tournaments tr ON tr.tournament_id = reg.tournament_id
JOIN users u ON u.user_id = tm.user_id
WHERE LOWER(u.username) = 'player_zeus'
  AND reg.registered_at >= tm.joined_at
  AND (tm.left_at IS NULL OR reg.registered_at <= tm.left_at)

UNION ALL

SELECT 'match' AS activity_type,
       COALESCE(m.completed_at, m.scheduled_at, tr.start_date::TIMESTAMPTZ) AS activity_at,
       g.name AS game_name,
       t.team_id,
       t.name AS team_name,
       t.tag AS team_tag,
       tr.tournament_id,
       tr.name AS tournament_name,
       m.match_id,
       m.status AS status,
       CASE
           WHEN m.status = 'completed' AND m.winner_team_id = tm.team_id THEN 'won'
           WHEN m.status = 'completed' THEN 'lost'
           ELSE m.status
       END AS details
FROM team_memberships tm
JOIN teams t ON t.team_id = tm.team_id
JOIN games g ON g.game_id = t.game_id
JOIN matches m ON tm.team_id IN (m.team1_id, m.team2_id)
JOIN tournaments tr ON tr.tournament_id = m.tournament_id
JOIN users u ON u.user_id = tm.user_id
WHERE LOWER(u.username) = 'player_zeus'
  AND m.status <> 'bye'
  AND COALESCE(m.completed_at, m.scheduled_at, tr.start_date::TIMESTAMPTZ) >= tm.joined_at
  AND (
      tm.left_at IS NULL
      OR COALESCE(m.completed_at, m.scheduled_at, tr.start_date::TIMESTAMPTZ) <= tm.left_at
  )

ORDER BY activity_at DESC, activity_type ASC;


-- ----------------------------------------------------------------------------
-- 3. UPDATE
-- ----------------------------------------------------------------------------

-- FR-02: Refresh session activity timestamp on request
UPDATE user_sessions
SET last_seen_at = now()
WHERE token_hash = repeat('a', 64)
  AND ended_at IS NULL;

-- FR-02: Close session on logout
UPDATE user_sessions
SET ended_at = now(),
    end_reason = 'logout'
WHERE token_hash = repeat('a', 64)
  AND ended_at IS NULL;

-- NFR-02: Expire any open sessions inactive for more than 30 minutes
UPDATE user_sessions
SET ended_at = now(),
    end_reason = 'expired'
WHERE ended_at IS NULL
  AND last_seen_at < now() - INTERVAL '30 minutes';

-- FR-009 / BS-013: Change a user's password hash and close all open sessions
-- (In the application, both statements run atomically in one transaction;
-- see app/system/users/auth.py.)
UPDATE users
SET password_hash = 'scrypt:32768:8:1$new_salt$new_hash_placeholder'
WHERE LOWER(username) = 'player_demo';

UPDATE user_sessions s
SET ended_at = GREATEST(now(), s.created_at),
    end_reason = 'password_changed'
FROM users u
WHERE s.user_id = u.user_id
  AND LOWER(u.username) = 'player_demo'
  AND s.ended_at IS NULL;

-- FR-04: Deactivate a user account and close all open sessions
-- (In the application, unfinished-tournament, last-admin, and captaincy/team
-- disband rules run in the same transaction; see app/system/users/admin.py.)
UPDATE users
SET is_active = FALSE,
    deactivated_at = now()
WHERE LOWER(username) = 'player_demo'
  AND is_active = TRUE;

UPDATE user_sessions s
SET ended_at = GREATEST(now(), s.created_at),
    end_reason = 'deactivated'
FROM users u
WHERE s.user_id = u.user_id
  AND LOWER(u.username) = 'player_demo'
  AND s.ended_at IS NULL;

-- FR-04: Re-activate a deactivated user account
UPDATE users
SET is_active = TRUE,
    deactivated_at = NULL
WHERE LOWER(username) = 'player_demo';

-- FR-05: Reassign a tournament to another active organizer
UPDATE tournaments
SET organizer_id = (
    SELECT u.user_id
    FROM users u
    JOIN user_roles ur ON ur.user_id = u.user_id
    JOIN roles r ON r.role_id = ur.role_id
    WHERE LOWER(u.username) = 'org_alpha'
      AND u.is_active = TRUE
      AND r.role_name = 'organizer'
)
WHERE tournament_id = 1;


-- ----------------------------------------------------------------------------
-- 4. DELETE (Milestone 2 Delete Policy)
-- ----------------------------------------------------------------------------
-- Per Milestone 2 (Section 6 & 8):
--   * Accounts in users are never hard-deleted (only deactivated via is_active)
--     so match history, rosters, and statistics preserve valid references.
--   * Physical DELETE in the users module is used only on user_roles when
--     revoking a non-player role (FR-05).

DELETE FROM user_roles ur
USING users u, roles r
WHERE ur.user_id = u.user_id
  AND ur.role_id = r.role_id
  AND LOWER(u.username) = 'player_demo'
  AND r.role_name = 'organizer';
