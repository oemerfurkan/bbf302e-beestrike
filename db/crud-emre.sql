-- ============================================================================
-- CRUD Operations & Complex Queries - Emre Erbekin (150240056)
-- Responsible Tables: placement_tiers, placements, tournament_status_history
-- Requirements: FR-001 to FR-007 (Parameterized Python versions in
--               app/system/stats/)
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. CREATE (INSERT) - FR-29: Finish tournament, log status & record placements
-- ----------------------------------------------------------------------------
-- In the application, these run inside a single transaction after locking the
-- tournament row (SELECT ... FOR UPDATE) and verifying all matches are completed.

INSERT INTO tournament_status_history
    (tournament_id, old_status, new_status, changed_by, note)
VALUES
    (1, 'ongoing', 'finished', 1, 'Final match completed; placements recorded.')
RETURNING history_id, tournament_id, old_status, new_status, changed_at;

-- Example 4-team tournament with 1,000.00 prize pool (50% / 30% / 20% split)
-- Decomposed into BCNF: placement_tiers (tier rules) + placements (team assignments):
INSERT INTO placement_tiers
    (tournament_id, place_from, place_to, eliminated_round, prize_amount)
VALUES
    (1, 1, 1, NULL, 500.00),  -- Champion tier (1st)
    (1, 2, 2, 2,    300.00),  -- Runner-up tier (2nd, lost in final round 2)
    (1, 3, 4, 1,    100.00)   -- Shared 3rd-4th tier (lost in semi-final round 1)
RETURNING tournament_id, place_from, place_to, eliminated_round, prize_amount;

INSERT INTO placements
    (tournament_id, team_id, place_from)
VALUES
    (1, 1, 1),  -- Champion (1st)
    (1, 2, 2),  -- Runner-up (2nd)
    (1, 3, 3),  -- Shared 3rd-4th
    (1, 4, 3)   -- Shared 3rd-4th
RETURNING tournament_id, team_id, place_from, recorded_at;


-- ----------------------------------------------------------------------------
-- 2. READ (SELECT) - FR-29 & FR-30: Placements and Tournament Status Timeline
-- ----------------------------------------------------------------------------

-- Read recorded final placements for a tournament (FR-29)
SELECT p.tournament_id,
       p.team_id,
       t.name AS team_name,
       t.tag AS team_tag,
       p.place_from,
       pt.place_to,
       pt.eliminated_round,
       pt.prize_amount,
       p.recorded_at
FROM placements p
JOIN placement_tiers pt
  ON pt.tournament_id = p.tournament_id
 AND pt.place_from = p.place_from
JOIN teams t ON t.team_id = p.team_id
WHERE p.tournament_id = 1
ORDER BY p.place_from ASC, t.name ASC;

-- Read chronological status history for a tournament (FR-30)
SELECT h.history_id,
       h.tournament_id,
       h.old_status,
       h.new_status,
       h.changed_by,
       u.username AS changed_by_username,
       h.changed_at,
       h.note
FROM tournament_status_history h
JOIN users u ON u.user_id = h.changed_by
WHERE h.tournament_id = 1
ORDER BY h.changed_at ASC, h.history_id ASC;


-- ----------------------------------------------------------------------------
-- 3. COMPLEX QUERY Q-11 (FR-33): Player Statistics and Tournament History
-- ----------------------------------------------------------------------------
-- Rule: A match counts for a player only if it is completed (non-bye) and the
-- player was on the team's roster at the match date (between joined_at and left_at).

-- Q-11a: Player aggregate career statistics
WITH player_matches AS (
    SELECT DISTINCT
           m.match_id,
           m.tournament_id,
           tm.team_id,
           (m.winner_team_id = tm.team_id) AS is_win
    FROM team_memberships tm
    JOIN matches m
      ON tm.team_id IN (m.team1_id, m.team2_id)
     AND m.status = 'completed'
     AND COALESCE(m.completed_at, m.scheduled_at) >= tm.joined_at
     AND (
         tm.left_at IS NULL
         OR COALESCE(m.completed_at, m.scheduled_at) <= tm.left_at
     )
    WHERE tm.user_id = 1
),
player_tournaments AS (
    SELECT DISTINCT tournament_id, team_id
    FROM player_matches
),
placement_summary AS (
    SELECT MIN(p.place_from) AS best_place,
           COUNT(*) FILTER (WHERE p.place_from = 1) AS championships
    FROM player_tournaments pt
    JOIN placements p
      ON p.tournament_id = pt.tournament_id
     AND p.team_id = pt.team_id
)
SELECT u.user_id,
       u.username,
       pp.gamertag,
       pp.country_code,
       COUNT(pm.match_id) AS matches_played,
       COUNT(pm.match_id) FILTER (WHERE pm.is_win) AS wins,
       COUNT(pm.match_id) FILTER (WHERE NOT pm.is_win) AS losses,
       CASE
           WHEN COUNT(pm.match_id) = 0 THEN 0.00
           ELSE ROUND(
               100.0 * COUNT(pm.match_id) FILTER (WHERE pm.is_win)
               / COUNT(pm.match_id),
               2
           )
       END AS win_rate,
       COUNT(DISTINCT pm.tournament_id) AS tournaments_played,
       ps.best_place,
       COALESCE(ps.championships, 0) AS championships
FROM users u
LEFT JOIN player_profiles pp ON pp.user_id = u.user_id
LEFT JOIN player_matches pm ON TRUE
CROSS JOIN placement_summary ps
WHERE u.user_id = 1
GROUP BY u.user_id, u.username, pp.gamertag, pp.country_code,
         ps.best_place, ps.championships;

-- Q-11b: Player per-tournament history with final placements
WITH player_matches AS (
    SELECT DISTINCT
           m.match_id,
           m.tournament_id,
           tm.team_id,
           (m.winner_team_id = tm.team_id) AS is_win
    FROM team_memberships tm
    JOIN matches m
      ON tm.team_id IN (m.team1_id, m.team2_id)
     AND m.status = 'completed'
     AND COALESCE(m.completed_at, m.scheduled_at) >= tm.joined_at
     AND (
         tm.left_at IS NULL
         OR COALESCE(m.completed_at, m.scheduled_at) <= tm.left_at
     )
    WHERE tm.user_id = 1
)
SELECT tr.tournament_id,
       tr.name AS tournament_name,
       tr.status AS tournament_status,
       tr.start_date,
       tr.end_date,
       g.game_id,
       g.name AS game_name,
       t.team_id,
       t.name AS team_name,
       t.tag AS team_tag,
       COUNT(pm.match_id) AS matches_played,
       COUNT(pm.match_id) FILTER (WHERE pm.is_win) AS wins,
       COUNT(pm.match_id) FILTER (WHERE NOT pm.is_win) AS losses,
       p.place_from,
       pt.place_to,
       pt.eliminated_round,
       pt.prize_amount
FROM player_matches pm
JOIN tournaments tr ON tr.tournament_id = pm.tournament_id
JOIN games g ON g.game_id = tr.game_id
JOIN teams t ON t.team_id = pm.team_id
LEFT JOIN placements p
  ON p.tournament_id = pm.tournament_id
 AND p.team_id = pm.team_id
LEFT JOIN placement_tiers pt
  ON pt.tournament_id = p.tournament_id
 AND pt.place_from = p.place_from
GROUP BY tr.tournament_id, tr.name, tr.status, tr.start_date, tr.end_date,
         g.game_id, g.name, t.team_id, t.name, t.tag,
         p.place_from, pt.place_to, pt.eliminated_round, pt.prize_amount
ORDER BY tr.start_date DESC, tr.tournament_id DESC;


-- ----------------------------------------------------------------------------
-- 4. UPDATE & DELETE Notes (Milestone 2 Immutability / Delete Policy)
-- ----------------------------------------------------------------------------
-- Per Milestone 2 (Section 6 & 8):
--   * placements are frozen once written when a tournament finishes (NFR-10).
--   * tournament_status_history is append-only (audit timeline).
--   * No hard deletes are performed on these tables in normal app workflows.
--
-- Status transition UPDATE executed alongside the INSERTs in FR-29:
UPDATE tournaments
SET status = 'finished'
WHERE tournament_id = 1
  AND status = 'ongoing';

-- Administrative note annotation on a history entry (does not alter statuses):
UPDATE tournament_status_history
SET note = 'Verified by organizer after final match review.'
WHERE history_id = 1;
