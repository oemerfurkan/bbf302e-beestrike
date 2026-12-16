-- Drops all BeeStrike tables. Development only.
DROP TABLE IF EXISTS
    tournament_status_history, placements, placement_tiers, result_reports, matches, registrations,
    tournaments, join_requests, team_memberships, teams, games,
    player_profiles, user_sessions, user_roles, roles, users
CASCADE;
