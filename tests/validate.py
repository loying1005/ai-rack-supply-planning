"""
Validation checks for the generated warehouse. Run after etl_load.py.
  python tests/validate.py [--scenario mid]
Each check prints PASS/FAIL; exit code 1 if anything fails.
"""
import argparse
import json
import os
import sys
from pathlib import Path

import psycopg2

ROOT = Path(__file__).resolve().parents[1]
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


def q(cur, sql):
    cur.execute("SET search_path TO scm;" + sql)
    return cur.fetchall()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default="mid")
    ap.add_argument("--dsn", default=os.environ.get("PG_DSN", "host=/tmp user=postgres dbname=rack_scm"))
    a = ap.parse_args()
    key = json.loads((ROOT / "tests" / f"injected_issues_answer_key_{a.scenario}.json").read_text())

    with psycopg2.connect(a.dsn) as conn, conn.cursor() as cur:
        # 1. BOM quantities per rack match the public specs (docs/assumptions.md section D)
        spec = {  # (product, part): qty per rack, with the spec it comes from
            ("GB300", "GB3-HPM"): 36,      # 18 trays x 2 HPM -> 72 GPUs / 36 CPUs
            ("GB300", "GB3-NVSW"): 9, ("GB300", "GB3-PSHELF"): 8, ("GB300", "GB3-PSU"): 48,
            ("GB300", "GB3-CX8"): 36, ("GB300", "GB3-BF3"): 18, ("GB300", "GB3-E1S"): 72,
            ("GB300", "SH-SN2201"): 2, ("GB300", "GB3-CART"): 4,
            ("VR", "VR2-HPM"): 36, ("VR", "VR2-NVSW"): 9, ("VR", "VR2-PSHELF"): 4, ("VR", "VR2-PSU"): 24,
            ("VR", "VR2-CX9"): 72,         # 4 modules x 18 trays = 144 ConnectX-9 SuperNICs
            ("VR", "VR2-BF4"): 18, ("VR", "VR2-E1S"): 72, ("VR", "SH-SN2201"): 2, ("VR", "VR2-CART"): 4,
        }
        got = dict(((p, c), n) for p, c, n in q(cur, "SELECT product_id, child_id, qty_per_rack FROM bom"))
        bad = {k: (v, got.get(k)) for k, v in spec.items() if got.get(k) != v}
        check("BOM qty per rack matches NVIDIA/Lenovo specs", not bad, str(bad) if bad else f"{len(spec)} lines")

        # 2. Inventory conservation (MES): end = start + receipts - consumption - injected scrap
        scrap = {(e["part_id"], e["week"]): e["qty"] for e in key["scrap_not_in_erp"]}
        rows = q(cur, """
            WITH cons AS (
                SELECT pw.week_no, b.child_id AS part_id, SUM(pw.racks_built * b.qty_per_rack) AS used
                FROM production_week pw JOIN bom b USING (product_id)
                JOIN dim_part p ON p.part_id = b.child_id
                WHERE (p.is_active_from_week IS NULL OR pw.week_no >= p.is_active_from_week)
                  AND (p.is_active_to_week IS NULL OR pw.week_no < p.is_active_to_week)
                  AND NOT (p.part_id LIKE '%-B' AND p.is_active_from_week IS NULL)
                GROUP BY 1, 2),
            rc AS (SELECT receipt_week AS week_no, part_id, SUM(qty_received) qty FROM receipt GROUP BY 1, 2)
            SELECT m.week_no, m.part_id, m.qty_on_hand, prev.qty_on_hand,
                   COALESCE(rc.qty, 0), COALESCE(cons.used, 0)
            FROM inventory_mes m
            JOIN inventory_mes prev ON prev.part_id = m.part_id AND prev.week_no = m.week_no - 1
            LEFT JOIN rc ON rc.part_id = m.part_id AND rc.week_no = m.week_no
            LEFT JOIN cons ON cons.part_id = m.part_id AND cons.week_no = m.week_no""")
        broken = [r for r in rows if r[2] != r[3] + r[4] - r[5] - scrap.get((r[1], r[0]), 0)]
        check("Inventory flow balances every part-week", not broken, f"{len(rows)} part-weeks; first bad: {broken[:1]}")

        # 3. No negative stock, no over-receipt, no shipping beyond orders
        neg = q(cur, "SELECT COUNT(*) FROM inventory_mes WHERE qty_on_hand < 0")[0][0]
        check("No negative physical inventory", neg == 0, f"{neg} rows")
        over = q(cur, """SELECT COUNT(*) FROM (SELECT po.po_id FROM purchase_order po JOIN receipt r USING (po_id)
                         GROUP BY po.po_id, po.qty_ordered HAVING SUM(r.qty_received) > po.qty_ordered) x""")[0][0]
        check("No PO received above ordered qty", over == 0)
        ahead = q(cur, """SELECT COUNT(*) FROM (
                    SELECT w.week_no, p.product_id,
                      (SELECT COUNT(*) FROM shipment s WHERE s.product_id=p.product_id AND s.ship_week<=w.week_no) shp,
                      (SELECT SUM(qty_racks) FROM customer_order c WHERE c.product_id=p.product_id AND c.due_week<=w.week_no) due
                    FROM dim_week w CROSS JOIN dim_product p) x WHERE shp > due""")[0][0]
        check("Cumulative shipments never exceed cumulative orders", ahead == 0)

        # 4. Test / bonepile integrity
        bp_pass = q(cur, "SELECT COUNT(*) FROM bonepile b JOIN rack_unit r USING (rack_serial) WHERE r.first_test='pass'")[0][0]
        check("Only failed racks enter bonepile", bp_pass == 0)
        sc_ship = q(cur, "SELECT COUNT(*) FROM bonepile b JOIN shipment s USING (rack_serial) WHERE b.disposition='scrapped'")[0][0]
        check("Scrapped racks are never shipped", sc_ship == 0)

        # 5. ETL found exactly the injected data-quality issues
        log = dict(((f, t), n) for f, t, n in q(cur, "SELECT source_file, issue_type, rows_affected FROM etl_issue_log"))
        check("ETL: duplicate receipts found = injected",
              log[("receipt_raw.csv", "exact duplicate rows")] == key["receipt_duplicate_rows"])
        check("ETL: non-ISO dates found = injected",
              log[("purchase_order_raw.csv", "non-ISO date format (MM/DD/YYYY)")] == key["po_mixed_date_format_rows"])
        check("ETL: missing supplier ids found = injected",
              log[("purchase_order_raw.csv", "missing supplier_id")] == key["po_missing_supplier_rows"])

        # 6. Reconciliation query classifies every injected ERP/MES incident correctly
        sql = (ROOT / "sql" / "queries" / "06_erp_mes_reconciliation.sql").read_text()
        cur.execute(sql)        # last statement = 6b root-cause summary
        found = {(r[0], r[5]) for r in cur.fetchall()}
        expected = ({(e["part_id"], "Physical loss/scrap not posted in ERP") for e in key["scrap_not_in_erp"]}
                    | {(e["part_id"], "Receipt posted late in ERP") for e in key["receipt_posting_lag"]}
                    | {(e["part_id"], "Booked to wrong storage location") for e in key["location_mismatch"]})
        check("Reconciliation root causes match the answer key", found == expected,
              f"found {len(found)}, expected {len(expected)}; missing {expected - found}; extra {found - expected}")

    print(f"\n{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
