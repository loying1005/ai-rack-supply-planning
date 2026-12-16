-- Q6. ERP vs MES inventory reconciliation and root-cause pattern.
-- Role: Project Coordinator (investigate data discrepancies, MES/SAP clean-up)
-- Patterns:
--   location only     : totals agree, split across storage locations differs
--   ERP > MES, lasting: physical loss/scrap not posted in ERP
--   ERP < MES, short  : goods received but posted late in ERP (check receipts that week)
SET search_path TO scm;

-- 6a. Every part-week where the two systems disagree
WITH e AS (SELECT week_no, part_id, SUM(qty_on_hand) tot,
                  STRING_AGG(location || '=' || qty_on_hand, ', ' ORDER BY location) split
           FROM inventory_erp GROUP BY 1, 2),
     m AS (SELECT week_no, part_id, SUM(qty_on_hand) tot,
                  STRING_AGG(location || '=' || qty_on_hand, ', ' ORDER BY location) split
           FROM inventory_mes GROUP BY 1, 2)
SELECT e.week_no, e.part_id, e.tot AS erp_qty, m.tot AS mes_qty, e.tot - m.tot AS erp_minus_mes,
       e.split AS erp_locations, m.split AS mes_locations,
       CASE WHEN e.tot = m.tot AND e.split <> m.split THEN 'location mismatch'
            WHEN e.tot > m.tot THEN 'ERP > MES'
            WHEN e.tot < m.tot THEN 'ERP < MES' END AS gap_type
FROM e JOIN m USING (week_no, part_id)
WHERE e.week_no >= 1 AND (e.tot <> m.tot OR e.split <> m.split)
ORDER BY e.part_id, e.week_no;

-- 6b. Root-cause summary: group consecutive weeks into incidents and classify
WITH gap AS (
    SELECT e.week_no, e.part_id, SUM(e.qty_on_hand) - MAX(m.tot) AS diff,
           COUNT(*) FILTER (WHERE e.location <> 'PLT1-RAW') AS n_other_loc
    FROM inventory_erp e
    JOIN (SELECT week_no, part_id, SUM(qty_on_hand) tot FROM inventory_mes GROUP BY 1, 2) m USING (week_no, part_id)
    WHERE e.week_no >= 1
    GROUP BY 1, 2
    HAVING SUM(e.qty_on_hand) <> MAX(m.tot) OR COUNT(*) FILTER (WHERE e.location <> 'PLT1-RAW') > 0
),
grp AS (SELECT *, week_no - ROW_NUMBER() OVER (PARTITION BY part_id, SIGN(diff) ORDER BY week_no) AS g FROM gap)
SELECT part_id, MIN(week_no) AS from_week, MAX(week_no) AS to_week, COUNT(*) AS n_weeks,
       MIN(diff) AS diff_units,
       CASE WHEN MAX(diff) = 0 THEN 'Booked to wrong storage location'
            WHEN MIN(diff) > 0 AND MAX(week_no) = 26 THEN 'Physical loss/scrap not posted in ERP'
            WHEN MAX(diff) < 0 AND EXISTS (SELECT 1 FROM receipt r WHERE r.part_id = grp.part_id
                                           AND r.receipt_week = MIN(grp.week_no) AND r.qty_received = -MIN(grp.diff))
                 THEN 'Receipt posted late in ERP'
            ELSE 'Investigate' END AS likely_root_cause
FROM grp
GROUP BY part_id, SIGN(diff), g
ORDER BY from_week;
