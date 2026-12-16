-- Q2. Forward shortage list with recovery week (as of a planning week).
-- Role: Material Planner (shortage analysis + recovery plan input)
-- For each part: weekly gross need (latest forecast x qty per rack) vs on-hand + open POs due in the future.
-- PAST-DUE POs (promised week already passed, not received) are NOT counted as supply: they are late and their
-- arrival is uncertain. They are listed separately as the expedite lever for the recovery plan.
-- MRP orders against promised dates, so a shortage appears exactly when suppliers miss those dates.
SET search_path TO scm;

WITH params AS (SELECT 20 AS asof_week, 8 AS look_ahead),       -- edit as-of week here
need AS (
    SELECT f.target_week AS week_no, b.child_id AS part_id,
           SUM(f.qty_racks * b.qty_per_rack) AS gross_need
    FROM forecast f, params
    JOIN bom b ON TRUE
    JOIN dim_part p ON p.part_id = b.child_id
    WHERE f.version_week = params.asof_week
      AND f.target_week BETWEEN params.asof_week + 1 AND params.asof_week + params.look_ahead
      AND b.product_id = f.product_id
      AND p.supply_type <> 'in_house'
      AND (p.is_active_from_week IS NULL OR f.target_week >= p.is_active_from_week)
      AND (p.is_active_to_week   IS NULL OR f.target_week <  p.is_active_to_week)
      AND NOT (p.part_id LIKE '%-B' AND p.is_active_from_week IS NULL)
    GROUP BY 1, 2
),
supply AS (           -- open PO quantity by promised week (planner's view; what has not arrived yet)
    SELECT po.part_id, po.promised_week AS week_no,
           SUM(po.qty_ordered - COALESCE(rc.qty, 0)) AS open_qty
    FROM purchase_order po
    LEFT JOIN (SELECT r.po_id, SUM(r.qty_received) qty
               FROM receipt r, params WHERE r.receipt_week <= params.asof_week GROUP BY 1) rc USING (po_id)
    , params
    WHERE po.order_week <= params.asof_week
    GROUP BY 1, 2
    HAVING SUM(po.qty_ordered - COALESCE(rc.qty, 0)) > 0
),
grid AS (
    SELECT n.part_id, n.week_no, n.gross_need,
           COALESCE(s.open_qty, 0) AS po_due,
           m.qty_on_hand AS onhand_asof
    FROM need n
    JOIN params ON TRUE
    LEFT JOIN supply s USING (part_id, week_no)
    JOIN inventory_mes m ON m.part_id = n.part_id AND m.week_no = params.asof_week
),
proj AS (
    SELECT g.*,
           onhand_asof
           + SUM(po_due - gross_need) OVER (PARTITION BY part_id ORDER BY week_no) AS projected_balance
    FROM grid g
)
SELECT p.part_id, d.description, d.supply_type, d.supplier_id,
       MIN(p.week_no)                    AS first_short_week,
       -MIN(p.projected_balance)         AS max_shortage_qty,
       (SELECT COALESCE(SUM(s.open_qty), 0) FROM supply s, params
         WHERE s.part_id = p.part_id AND s.week_no <= params.asof_week)         AS past_due_po_qty,   -- expedite
       (SELECT MIN(s.week_no) FROM supply s, params
         WHERE s.part_id = p.part_id AND s.week_no > params.asof_week)          AS next_po_week,
       d.lead_time_weeks
FROM proj p
JOIN dim_part d USING (part_id)
WHERE p.projected_balance < 0
GROUP BY p.part_id, d.description, d.supply_type, d.supplier_id, d.lead_time_weeks
ORDER BY first_short_week, max_shortage_qty DESC;
