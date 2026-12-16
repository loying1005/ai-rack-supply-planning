-- Q4. Supplier on-time delivery (line level) and lateness.
-- Role: all three (supply risk); Coordinator (KPI tracker)
-- On time = full PO quantity received by the promised week.
SET search_path TO scm;

WITH po_recv AS (
    SELECT po.po_id, po.part_id, po.supplier_id, po.promised_week, po.qty_ordered,
           MAX(r.receipt_week)  AS last_receipt_week,
           SUM(r.qty_received)  AS qty_received,
           SUM(r.qty_received) FILTER (WHERE r.receipt_week <= po.promised_week) AS qty_on_time
    FROM purchase_order po
    JOIN receipt r USING (po_id)
    WHERE po.promised_week BETWEEN 1 AND 26
    GROUP BY 1, 2, 3, 4, 5
    HAVING SUM(r.qty_received) >= po.qty_ordered          -- fully received lines only
)
SELECT s.supplier_id, s.supplier_name,
       COUNT(*)                                                            AS po_lines,
       ROUND(100.0 * AVG((COALESCE(qty_on_time, 0) >= qty_ordered)::int), 1) AS otd_line_pct,
       ROUND(100.0 * SUM(COALESCE(qty_on_time, 0)) / SUM(qty_ordered), 1)   AS otd_qty_pct,
       ROUND(AVG(GREATEST(last_receipt_week - promised_week, 0))
             FILTER (WHERE last_receipt_week > promised_week), 2)          AS avg_weeks_late_when_late
FROM po_recv p
JOIN dim_supplier s USING (supplier_id)
GROUP BY 1, 2
ORDER BY otd_line_pct;
