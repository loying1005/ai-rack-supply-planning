-- Inventory health by part and week (feeds the Tableau Inventory Health dashboard).
-- Role: Material Planner (inventory health), Data Analyst (trend view)
-- Weeks of cover = MES on-hand at end of week w / average weekly need over weeks w+1 .. w+13,
-- using the forecast version published in week w (what the planner knew that week).
-- Same definition as Q5 (05_excess_obsolete.sql), which is the week-26 slice of this table.
-- ERP on-hand (all storage locations) is shown next to MES so book-vs-physical gaps are visible per week.
SET search_path TO scm;

WITH params AS (SELECT 13::numeric AS coverage_weeks,
                       (SELECT param_value::numeric FROM scenario_parameter
                        WHERE param_name = 'safety_stock_weeks') AS ss_weeks),
need AS (
    SELECT f.version_week AS week_no, b.child_id AS part_id,
           SUM(f.qty_racks * b.qty_per_rack)::numeric AS need_13w
    FROM forecast f, params
    JOIN bom b ON TRUE
    JOIN dim_part p ON p.part_id = b.child_id
    WHERE f.version_week BETWEEN 1 AND 26
      AND f.target_week BETWEEN f.version_week + 1 AND f.version_week + params.coverage_weeks
      AND b.product_id = f.product_id
      AND p.supply_type <> 'in_house'
      AND (p.is_active_from_week IS NULL OR f.target_week >= p.is_active_from_week)
      AND (p.is_active_to_week   IS NULL OR f.target_week <  p.is_active_to_week)
      AND NOT (p.part_id LIKE '%-B' AND p.is_active_from_week IS NULL)
    GROUP BY 1, 2
),
mes AS (SELECT week_no, part_id, SUM(qty_on_hand) AS mes_qty FROM inventory_mes GROUP BY 1, 2),
erp AS (SELECT week_no, part_id, SUM(qty_on_hand) AS erp_qty FROM inventory_erp GROUP BY 1, 2),
base AS (
    SELECT m.week_no, m.part_id, d.description, d.product_scope, d.supply_type, d.supplier_id,
           m.mes_qty, e.erp_qty, COALESCE(n.need_13w, 0) AS need_13w,
           COALESCE(n.need_13w, 0) / params.coverage_weeks AS avg_weekly_need,
           params.ss_weeks
    FROM mes m
    JOIN dim_part d USING (part_id)
    LEFT JOIN erp e USING (week_no, part_id)
    LEFT JOIN need n USING (week_no, part_id)
    CROSS JOIN params
    WHERE m.week_no BETWEEN 1 AND 26
)
SELECT week_no, part_id, description, product_scope, supply_type, supplier_id,
       mes_qty                                                   AS on_hand_mes,
       erp_qty                                                   AS on_hand_erp,
       erp_qty - mes_qty                                         AS erp_minus_mes,
       ROUND(avg_weekly_need, 1)                                 AS avg_weekly_need,
       ss_weeks                                                  AS safety_stock_weeks,
       ROUND(avg_weekly_need * ss_weeks)                         AS safety_stock_units,
       CASE WHEN avg_weekly_need = 0 THEN NULL
            ELSE ROUND(mes_qty / avg_weekly_need, 1) END         AS weeks_of_cover,
       CASE WHEN avg_weekly_need = 0 THEN 'No forward demand'
            WHEN mes_qty / avg_weekly_need < ss_weeks THEN 'Below safety stock'
            WHEN mes_qty / avg_weekly_need < 2 * ss_weeks THEN 'Watch (< 2x safety stock)'
            ELSE 'Healthy' END                                   AS cover_status
FROM base
ORDER BY part_id, week_no;
