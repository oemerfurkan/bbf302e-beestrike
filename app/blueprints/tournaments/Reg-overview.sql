SELECT
    t.tournament_id,
    t.name AS tournament_name,
    t.status AS tournament_status,
    t.max_teams,

    COUNT(r.registration_id) AS total_registrations,

    COUNT(r.registration_id)
        FILTER (WHERE r.status = 'approved') AS approved_count,

    COUNT(r.registration_id)
        FILTER (WHERE r.status = 'pending') AS pending_count,

    COUNT(r.registration_id)
        FILTER (WHERE r.status = 'rejected') AS rejected_count,

    COUNT(r.registration_id)
        FILTER (WHERE r.status = 'withdrawn') AS withdrawn_count,

    t.max_teams - COUNT(r.registration_id)
        FILTER (WHERE r.status = 'approved') AS remaining_slots

FROM tournaments t

LEFT JOIN registrations r
    ON t.tournament_id = r.tournament_id

GROUP BY
    t.tournament_id,
    t.name,
    t.status,
    t.max_teams

ORDER BY
    t.start_date DESC;
