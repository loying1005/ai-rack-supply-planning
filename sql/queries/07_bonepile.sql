-- Q7. Bonepile tracking: weekly balance, aging and disposition.
-- Role: Project Coordinator (bonepile disposition follow-up)
SET search_path TO scm;

-- 7a. Weekly bonepile balance by product (racks waiting at end of week)
SELECT w.week_no, r.product_id,
       COUNT(*) FILTER (WHERE b.enter_week = w.week_no)                            AS entered,
       COUNT(*) FILTER (WHERE b.exit_week = w.week_no AND b.disposition = 'repaired') AS repaired,
       COUNT(*) FILTER (WHERE b.exit_week = w.week_no AND b.disposition = 'scrapped') AS scrapped,
       COUNT(*) FILTER (WHERE b.enter_week <= w.week_no
                          AND (b.exit_week IS NULL OR b.exit_week > w.week_no))      AS in_bonepile_eow
FROM dim_week w
CROSS JOIN (SELECT DISTINCT product_id FROM rack_unit) p
JOIN bonepile b ON TRUE
JOIN rack_unit r ON r.rack_serial = b.rack_serial AND r.product_id = p.product_id
WHERE w.week_no BETWEEN 1 AND 26
GROUP BY 1, 2
ORDER BY 2, 1;

-- 7b. Open bonepile at end of window with age (the coordinator's follow-up list)
SELECT b.rack_serial, r.product_id, b.enter_week, 26 - b.enter_week AS age_weeks
FROM bonepile b JOIN rack_unit r USING (rack_serial)
WHERE b.exit_week IS NULL
ORDER BY age_weeks DESC;

-- 7c. First-pass yield and repair outcomes, analysis window only
SELECT r.product_id,
       COUNT(*)                                                          AS racks_built,
       ROUND(100.0 * AVG((r.first_test = 'pass')::int), 1)               AS first_pass_yield_pct,
       COUNT(b.*)                                                        AS into_bonepile,
       COUNT(*) FILTER (WHERE b.disposition = 'repaired')                AS repaired,
       COUNT(*) FILTER (WHERE b.disposition = 'scrapped')                AS scrapped,
       ROUND(AVG(b.exit_week - b.enter_week) FILTER (WHERE b.exit_week IS NOT NULL), 1) AS avg_weeks_in_bonepile
FROM rack_unit r LEFT JOIN bonepile b USING (rack_serial)
WHERE r.build_week BETWEEN 1 AND 26
GROUP BY 1;
