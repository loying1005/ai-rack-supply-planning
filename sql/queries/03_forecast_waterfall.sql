-- Q3. Forecast waterfall + revision statistics.
-- Role: Material Planner (weekly forecast review, waterfall analysis)
SET search_path TO scm;

-- 3a. Waterfall matrix (long format; pivot in Excel/Tableau): rows = version week, columns = target week
SELECT product_id, version_week, target_week, qty_racks,
       target_week - version_week AS weeks_out
FROM forecast
WHERE version_week BETWEEN 1 AND 26 AND target_week BETWEEN 14 AND 26
ORDER BY product_id, version_week, target_week;

-- 3b. For each target week: first forecast (26 weeks out) vs firm order, and how many times it changed
WITH hist AS (
    SELECT product_id, target_week, version_week, qty_racks,
           LAG(qty_racks) OVER (PARTITION BY product_id, target_week ORDER BY version_week) AS prev_qty
    FROM forecast
)
SELECT h.product_id, h.target_week,
       MAX(h.qty_racks) FILTER (WHERE h.version_week = h.target_week - 26) AS first_forecast,
       MAX(h.qty_racks) FILTER (WHERE h.version_week = h.target_week)      AS firm_order,
       MAX(h.qty_racks) - MIN(h.qty_racks)                                AS peak_to_trough,
       COUNT(*) FILTER (WHERE h.prev_qty IS NOT NULL AND h.qty_racks <> h.prev_qty) AS n_changes
FROM hist h
WHERE h.target_week BETWEEN 1 AND 26
GROUP BY h.product_id, h.target_week
ORDER BY h.product_id, h.target_week;

-- 3c. Forecast error by horizon (how much to trust a forecast N weeks out)
SELECT f.product_id, f.target_week - f.version_week AS weeks_out,
       ROUND(AVG(ABS(f.qty_racks - c.qty_racks)::numeric / NULLIF(c.qty_racks, 0)) * 100, 1) AS mape_pct,
       ROUND(AVG((f.qty_racks - c.qty_racks)::numeric), 2)                                   AS bias_racks,
       COUNT(*) AS n
FROM forecast f
JOIN customer_order c ON c.product_id = f.product_id AND c.due_week = f.target_week
WHERE f.target_week BETWEEN 1 AND 26 AND c.qty_racks > 0
GROUP BY 1, 2
ORDER BY 1, 2;
