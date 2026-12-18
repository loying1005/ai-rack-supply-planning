"""
Export the business queries in sql/queries/ (plus the base tables the workbook needs) to CSV for Excel.

Every CSV is produced by SQL against the loaded database; nothing is typed in by hand.
Output goes to excel/data/ and is read by src/build_workbook.py.

  Query files are split into their statements (03 -> 03a/03b/03c, ...). Two files are run with
  in-memory variations; the .sql files themselves are never edited:
    02_shortage_list.sql   run once per as-of week 1..26 (the file hard-codes week 20)
    01_ctb_weekly.sql      its 'avail' CTE is also exported per part, for the top-5 constraint table

Usage:  python src/export_for_excel.py [--dsn "..."] [--out excel/data]
        The DSN defaults to the PG_DSN environment variable, as in etl_load.py.
"""
from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

import pandas as pd
import psycopg2

ROOT = Path(__file__).resolve().parents[1]
QDIR = ROOT / "sql" / "queries"


def statements(path: Path) -> list[str]:
    """Split a query file into its SELECT/WITH statements (drops comments and SET search_path)."""
    text = re.sub(r"--[^\n]*", "", path.read_text())      # comments may contain ';' (no '--' in literals)
    parts = [s.strip() for s in text.split(";")]
    return [s for s in parts if s and not s.upper().startswith("SET ")]


def run(cur, sql: str) -> pd.DataFrame:
    cur.execute(sql)
    cols = [d[0] for d in cur.description]
    return pd.DataFrame(cur.fetchall(), columns=cols)


def ctb_parts_sql() -> str:
    """Q1's own CTEs (active_bom, avail), returning every part instead of only the gating one."""
    q1 = statements(QDIR / "01_ctb_weekly.sql")[0]
    head = q1.split("ranked AS")[0].rstrip().rstrip(",")
    return head + ("\nSELECT week_no, product_id, part_id, qty_per_rack, available FROM avail"
                   "\nWHERE week_no BETWEEN 1 AND 26 ORDER BY product_id, week_no, part_id")


def shortage_all_weeks(cur) -> pd.DataFrame:
    q2 = statements(QDIR / "02_shortage_list.sql")[0]
    if "20 AS asof_week" not in q2:
        raise ValueError("02_shortage_list.sql no longer contains '20 AS asof_week'")
    frames = []
    for wk in range(1, 27):
        df = run(cur, q2.replace("20 AS asof_week", f"{wk} AS asof_week"))
        df.insert(0, "asof_week", wk)
        frames.append(df)
    return pd.concat(frames, ignore_index=True)


BASE_TABLES = {
    "bom": """SELECT b.product_id, b.child_id AS part_id, p.description, p.supply_type, p.supplier_id,
                     b.bom_level, b.qty_per_parent, b.qty_per_rack
              FROM bom b JOIN dim_part p ON p.part_id = b.child_id ORDER BY b.product_id, b.bom_level, b.child_id""",
    "parts": "SELECT * FROM dim_part ORDER BY part_id",
    "eco": "SELECT * FROM eco_event ORDER BY eco_id",
    "suppliers": "SELECT * FROM dim_supplier ORDER BY supplier_id",
    "purchase_orders": """SELECT po_id, part_id, supplier_id, order_week, promised_week, qty_ordered, status, order_date
                          FROM purchase_order ORDER BY po_id""",
    "receipts": "SELECT receipt_id, po_id, part_id, receipt_week, qty_received FROM receipt ORDER BY receipt_id",
    "inventory_mes": """SELECT week_no, part_id, SUM(qty_on_hand) AS qty_on_hand FROM inventory_mes
                        WHERE week_no BETWEEN 0 AND 26 GROUP BY 1, 2 ORDER BY part_id, week_no""",
    "weeks": "SELECT week_no, week_start, fiscal_qtr FROM dim_week WHERE week_no BETWEEN 1 AND 26 ORDER BY week_no",
    "products": "SELECT * FROM dim_product ORDER BY product_id",
    "parameters": "SELECT param_name, param_value, param_type, evidence_ref FROM scenario_parameter ORDER BY param_name",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("PG_DSN", "host=/tmp user=postgres dbname=rack_scm"))
    ap.add_argument("--out", default=str(ROOT / "excel" / "data"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    results: dict[str, pd.DataFrame] = {}
    with psycopg2.connect(a.dsn) as conn, conn.cursor() as cur:
        cur.execute("SET search_path TO scm")
        scenario = run(cur, "SELECT param_value FROM scenario_parameter WHERE param_name = 'scenario'").iloc[0, 0]
        if scenario != "mid":
            raise SystemExit(f"Database holds scenario '{scenario}'; the workbook is built from 'mid'.")

        for path in sorted(QDIR.glob("*.sql")):
            stem = path.stem                      # e.g. 03_forecast_waterfall
            if stem.startswith("02_"):
                results[stem] = shortage_all_weeks(cur)
                continue
            stmts = statements(path)
            if len(stmts) == 1:
                results[stem] = run(cur, stmts[0])
            else:
                num, name = stem.split("_", 1)
                for letter, sql in zip("abcdefgh", stmts):
                    results[f"{num}{letter}_{name}"] = run(cur, sql)

        results["01x_ctb_part_availability"] = run(cur, ctb_parts_sql())
        for name, sql in BASE_TABLES.items():
            results[f"base_{name}"] = run(cur, sql)

    for name, df in results.items():
        df.to_csv(out / f"{name}.csv", index=False)
        print(f"  {name + '.csv':42s} {len(df):6d} rows")
    print(f"Wrote {len(results)} files to {out}")


if __name__ == "__main__":
    main()
