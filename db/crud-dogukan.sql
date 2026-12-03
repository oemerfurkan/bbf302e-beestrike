-- ============================================================================
-- CRUD Operations & Complex Queries - Doğukan Duran (150220333)
-- Responsible Tables: games, teams, team_memberships, join_requests
-- ============================================================================

-- 1. CREATE (INSERT)
INSERT INTO games (name, genre, team_size)
VALUES ('Valorant', 'Tactical FPS', 5)
RETURNING game_id, name, team_size;

WITH new_team AS (
    INSERT INTO teams (game_id, name, tag, captain_id)
    VALUES (1, 'BeeStrike Alpha', 'BSA', 1)
    RETURNING team_id, captain_id, created_at
)
INSERT INTO team_memberships (team_id, user_id, joined_at)
SELECT team_id, captain_id, created_at
FROM new_team
RETURNING membership_id, team_id, user_id;

INSERT INTO join_requests (team_id, user_id, message)
VALUES (1, 2, 'Main controller/initiator, looking for competitive team.')
RETURNING request_id, status, created_at;

-- 2. READ (SELECT) & Complex Queries (Q-04, Q-05)
-- Q-04: Team search with roster fill
SELECT
    t.team_id,
    t.name AS team_name,
    t.tag,
    g.name AS game_name,
    pp.gamertag AS captain_gamertag,
    COUNT(tm.membership_id) AS current_roster_size,
    g.team_size AS max_roster_size,
    t.status
FROM teams t
JOIN games g ON t.game_id = g.game_id
JOIN users u ON t.captain_id = u.user_id
LEFT JOIN player_profiles pp ON u.user_id = pp.user_id
LEFT JOIN team_memberships tm ON t.team_id = tm.team_id AND tm.left_at IS NULL
WHERE t.status = 'active'
  AND (t.name ILIKE '%Bee%' OR t.tag ILIKE '%BSA%')
GROUP BY t.team_id, t.name, t.tag, g.name, pp.gamertag, g.team_size, t.status
ORDER BY t.created_at DESC;

-- Q-05: Pending join requests of a captain with acceptability
SELECT
    jr.request_id,
    jr.user_id AS requester_id,
    pp.gamertag AS requester_gamertag,
    jr.message,
    jr.created_at,
    (
        (SELECT COUNT(*) FROM team_memberships tm WHERE tm.team_id = t.team_id AND tm.left_at IS NULL) < g.team_size
        AND NOT EXISTS (
            SELECT 1
            FROM team_memberships tm2
            JOIN teams t2 ON tm2.team_id = t2.team_id
            WHERE tm2.user_id = jr.user_id
              AND tm2.left_at IS NULL
              AND t2.game_id = t.game_id
        )
    ) AS can_accept
FROM join_requests jr
JOIN teams t ON jr.team_id = t.team_id
JOIN games g ON t.game_id = g.game_id
LEFT JOIN player_profiles pp ON jr.user_id = pp.user_id
WHERE t.team_id = 1
  AND jr.status = 'pending'
ORDER BY jr.created_at ASC;

-- 3. UPDATE
UPDATE games SET team_size = 5 WHERE game_id = 1;

UPDATE join_requests
SET status = 'accepted', decided_by = 1, decided_at = now()
WHERE request_id = 1 AND status = 'pending';

UPDATE team_memberships
SET left_at = now(), leave_reason = 'removed'
WHERE team_id = 1 AND user_id = 2 AND left_at IS NULL;

UPDATE teams SET captain_id = 2 WHERE team_id = 1 AND status = 'active';

UPDATE teams SET status = 'disbanded', disbanded_at = now()
WHERE team_id = 1 AND status = 'active';

-- 4. DELETE
DELETE FROM games WHERE game_id = 99;
