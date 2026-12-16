-- Q5. Excess & Obsolete (E&O) at the end of the window.
-- Role: Material Planner (balance inventory, limit E&O)
-- Obsolete = part no longer used after an ECO cut-in (no future demand by design).
-- Excess   = on-hand above the next 13 weeks of forecast need + safety stock.
-- Units for all parts; USD only where a public cost estimate exists (J11). Lot-for-lot -> E&O is understated (L5).
SET search_path TO scm;

WITH params AS (SELECT 26 AS asof_week, 13::numeric AS coverage_weeks,
                       (SELECT param_value::numeric FROM scenario_parameter
                        WHERE param_name = 'safety_stock_weeks') AS ss_weeks),
need AS (
    SELECT b.child_id AS part_id, SUM(f.qty_racks * b.qty_per_rack)::numeric AS need_13w
    FROM forecast f, params
    JOIN bom b ON TRUE
    JOIN dim_part p ON p.part_id = b.child_id
    WHERE f.version_week = params.asof_week
      AND f.target_week BETWEEN params.asof_week + 1 AND params.asof_week + params.coverage_weeks
      AND b.product_id = f.product_id
      AND (p.is_active_from_week IS NULL OR f.target_week >= p.is_active_from_week)
      AND (p.is_active_to_week   IS NULL OR f.target_week <  p.is_active_to_week)
      AND NOT (p.part_id LIKE '%-B' AND p.is_active_from_week IS NULL)
    GROUP BY 1
),
stock AS (
    SELECT m.part_id, m.qty_on_hand
    FROM inventory_mes m, params WHERE m.week_no = params.asof_week
),
last_rcpt AS (SELECT part_id, MAX(receipt_week) AS last_receipt_week FROM receipt GROUP BY 1)
SELECT d.part_id, d.description, d.product_scope,
       s.qty_on_hand,
       COALESCE(n.need_13w, 0)                                   AS need_next_13w,
       ROUND(COALESCE(n.need_13w, 0) / params.coverage_weeks * params.ss_weeks) AS safety_stock,
       CASE WHEN d.is_active_to_week IS NOT NULL AND d.is_active_to_week <= params.asof_week + 1
            THEN 'obsolete (ECO)'
            WHEN s.qty_on_hand > COALESCE(n.need_13w, 0) * (1 + params.ss_weeks / params.coverage_weeks)
            THEN 'excess' ELSE 'ok' END                          AS eo_class,
       GREATEST(s.qty_on_hand - ROUND(COALESCE(n.need_13w, 0) * (1 + params.ss_weeks / params.coverage_weeks)), 0)
                                                                 AS eo_units,
       ROUND(GREATEST(s.qty_on_hand - COALESCE(n.need_13w, 0) * (1 + params.ss_weeks / params.coverage_weeks), 0)
             * d.unit_cost_usd)                                  AS eo_value_usd,     -- NULL = no public cost
       params.asof_week - lr.last_receipt_week                   AS weeks_since_last_receipt,
       CASE WHEN COALESCE(n.need_13w, 0) = 0 THEN NULL
            ELSE ROUND(s.qty_on_hand / (n.need_13w / params.coverage_weeks), 1) END AS weeks_of_cover
FROM dim_part d
JOIN stock s USING (part_id)
LEFT JOIN need n USING (part_id)
LEFT JOIN last_rcpt lr USING (part_id)
CROSS JOIN params
WHERE s.qty_on_hand > 0
ORDER BY (CASE WHEN d.is_active_to_week IS NOT NULL THEN 0 ELSE 1 END), eo_units DESC;
