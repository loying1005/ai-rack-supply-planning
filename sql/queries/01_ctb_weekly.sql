-- Q1. Weekly Clear-to-Build (CTB) and gating part, recomputed from inventory + receipts.
-- Role: Material Planner (weekly CTB report)
-- CTB per part = floor(available / qty per rack); rack CTB = min over parts; gating part = the argmin.
-- available = MES on-hand at end of previous week + receipts this week (before builds).
-- Note: the shared part SH-SN2201 is shown at full availability for each product (standard per-product CTB).
SET search_path TO scm;

WITH active_bom AS (               -- parts each product actually uses in each week (ECO-aware)
    SELECT w.week_no, b.product_id, b.child_id AS part_id, b.qty_per_rack
    FROM dim_week w
    JOIN bom b ON TRUE
    JOIN dim_part p ON p.part_id = b.child_id
    WHERE p.supply_type <> 'in_house'
      AND (p.is_active_from_week IS NULL OR w.week_no >= p.is_active_from_week)
      AND (p.is_active_to_week   IS NULL OR w.week_no <  p.is_active_to_week)
      AND NOT (p.part_id LIKE '%-B' AND p.is_active_from_week IS NULL)   -- rev B not cut in this scenario
),
avail AS (
    SELECT ab.week_no, ab.product_id, ab.part_id, ab.qty_per_rack,
           COALESCE(m.qty_on_hand, 0) + COALESCE(r.qty, 0) AS available
    FROM active_bom ab
    LEFT JOIN inventory_mes m ON m.part_id = ab.part_id AND m.week_no = ab.week_no - 1
    LEFT JOIN (SELECT part_id, receipt_week, SUM(qty_received) AS qty
               FROM receipt GROUP BY 1, 2) r
           ON r.part_id = ab.part_id AND r.receipt_week = ab.week_no
),
ranked AS (
    SELECT *, available / qty_per_rack AS part_ctb,
           ROW_NUMBER() OVER (PARTITION BY week_no, product_id
                              ORDER BY available / qty_per_rack, part_id) AS rn
    FROM avail
)
SELECT r.week_no,
       r.product_id,
       pw.build_target                                   AS demand_to_build,
       r.part_ctb                                        AS ctb_racks,
       pw.racks_built,
       GREATEST(pw.build_target - r.part_ctb, 0)         AS material_short_racks,
       CASE WHEN r.part_ctb < pw.build_target THEN r.part_id END AS gating_part,
       CASE WHEN pw.build_target = 0 THEN NULL
            ELSE ROUND(100.0 * LEAST(r.part_ctb, pw.build_target) / pw.build_target, 1) END AS ctb_attainment_pct
FROM ranked r
JOIN production_week pw USING (week_no, product_id)
WHERE r.rn = 1 AND r.week_no >= 1
ORDER BY r.product_id, r.week_no;
