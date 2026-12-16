-- Q8. Weekly KPI table (feeds the Tableau executive page).
-- Role: Data Analyst (dashboard source), Coordinator (KPI tracker)
-- OTD (FIFO): racks due in week t count as on time if cumulative shipments by week t cover them.
SET search_path TO scm;

WITH due AS (
    SELECT product_id, due_week AS week_no, qty_racks,
           SUM(qty_racks) OVER (PARTITION BY product_id ORDER BY due_week) AS cum_due
    FROM customer_order
),
shp AS (
    SELECT w.week_no, p.product_id,
           (SELECT COUNT(*) FROM shipment s WHERE s.product_id = p.product_id AND s.ship_week <= w.week_no) AS cum_shipped,
           (SELECT COUNT(*) FROM shipment s WHERE s.product_id = p.product_id AND s.ship_week = w.week_no)  AS shipped
    FROM dim_week w CROSS JOIN dim_product p
),
otd AS (
    SELECT d.product_id, d.week_no, d.qty_racks AS due, s.shipped, s.cum_shipped, d.cum_due,
           LEAST(d.qty_racks, GREATEST(s.cum_shipped - (d.cum_due - d.qty_racks), 0)) AS on_time
    FROM due d JOIN shp s USING (product_id, week_no)
),
fpy AS (
    SELECT product_id, build_week AS week_no, COUNT(*) AS built,
           AVG((first_test = 'pass')::int) AS fpy
    FROM rack_unit GROUP BY 1, 2
)
SELECT o.week_no, wk.week_start, wk.fiscal_qtr, o.product_id,
       o.due                                                   AS racks_due,
       o.shipped                                               AS racks_shipped,
       ROUND(100.0 * o.on_time / NULLIF(o.due, 0), 1)          AS otd_pct,
       o.cum_due - o.cum_shipped                               AS backlog_racks,
       pw.build_target, pw.ctb_racks, pw.racks_built,
       ROUND(100.0 * LEAST(pw.ctb_racks, pw.build_target) / NULLIF(pw.build_target, 0), 1) AS ctb_attainment_pct,
       pw.gating_part_id,
       ROUND(100.0 * f.fpy, 1)                                 AS first_pass_yield_pct
FROM otd o
JOIN dim_week wk USING (week_no)
JOIN production_week pw USING (week_no, product_id)
LEFT JOIN fpy f USING (product_id, week_no)
WHERE o.week_no BETWEEN 1 AND 26
ORDER BY o.product_id, o.week_no;
