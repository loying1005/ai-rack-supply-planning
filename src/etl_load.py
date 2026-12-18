"""
ETL: clean the raw CSV extracts and load them into PostgreSQL (schema scm).

Data-quality rules (each fix is written to scm.etl_issue_log):
  receipt_raw.csv         exact duplicate rows            -> drop duplicates
  purchase_order_raw.csv  mixed date formats (MM/DD/YYYY) -> parse both, store ISO DATE
  purchase_order_raw.csv  missing supplier_id             -> fill from part master (single-source parts)

Usage:  python src/etl_load.py [--raw data/raw] [--dsn "host=/tmp user=postgres dbname=rack_scm"]
"""
from __future__ import annotations

import argparse
import io
import os
from pathlib import Path

import pandas as pd
import psycopg2

ROOT = Path(__file__).resolve().parents[1]

LOAD_ORDER = [
    "dim_week", "dim_product", "dim_supplier", "dim_part", "bom", "eco_event",
    "forecast", "customer_order", "purchase_order", "receipt",
    "inventory_erp", "inventory_mes", "production_week", "rack_unit", "bonepile", "shipment",
    "scenario_parameter",
]


def clean(raw: Path):
    tables, log = {}, []
    for name in LOAD_ORDER:
        f = raw / f"{name}.csv"
        if f.exists():
            tables[name] = pd.read_csv(f)

    # --- receipts: duplicates
    rc = pd.read_csv(raw / "receipt_raw.csv")
    dup = int(rc.duplicated().sum())
    tables["receipt"] = rc.drop_duplicates().sort_values("receipt_id")
    log.append(("receipt_raw.csv", "exact duplicate rows", dup, "dropped duplicates"))

    # --- purchase orders: date formats + missing supplier
    po = pd.read_csv(raw / "purchase_order_raw.csv", dtype={"supplier_id": "string"})
    iso = pd.to_datetime(po.order_date, format="%Y-%m-%d", errors="coerce")
    us = pd.to_datetime(po.order_date, format="%m/%d/%Y", errors="coerce")
    n_us = int((iso.isna() & us.notna()).sum())
    po["order_date"] = iso.fillna(us).dt.date
    if po.order_date.isna().any():
        raise ValueError("unparseable order_date values remain")
    log.append(("purchase_order_raw.csv", "non-ISO date format (MM/DD/YYYY)", n_us, "parsed and stored as DATE"))

    missing = po.supplier_id.isna() | (po.supplier_id.str.strip() == "")
    part_sup = tables["dim_part"].set_index("part_id").supplier_id
    po.loc[missing, "supplier_id"] = po.loc[missing, "part_id"].map(part_sup)
    log.append(("purchase_order_raw.csv", "missing supplier_id", int(missing.sum()),
                "filled from part master (all parts single-source)"))
    if po.supplier_id.isna().any():
        raise ValueError("supplier_id still missing after fill")
    tables["purchase_order"] = po[["po_id", "part_id", "supplier_id", "order_week", "order_date",
                                   "promised_week", "qty_ordered", "status"]]

    # --- consistency checks that should never fail
    assert tables["receipt"].receipt_id.is_unique
    over = (tables["receipt"].groupby("po_id").qty_received.sum()
            - po.set_index("po_id").qty_ordered).dropna()
    assert (over <= 0).all(), "a PO received more than ordered"
    return tables, log


def copy_df(cur, table, df):
    df = df.copy()
    for c in df.columns:  # CSV round-trip turns nullable ints into floats (12 -> 12.0)
        if df[c].dtype.kind == "f" and df[c].dropna().mod(1).eq(0).all():
            df[c] = df[c].astype("Int64")
    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, na_rep="\\N")
    buf.seek(0)
    cols = ",".join(df.columns)
    cur.copy_expert(f"COPY scm.{table} ({cols}) FROM STDIN WITH (FORMAT csv, NULL '\\N')", buf)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=str(ROOT / "data" / "raw"))
    ap.add_argument("--dsn", default=os.environ.get("PG_DSN", "host=/tmp user=postgres dbname=rack_scm"))
    a = ap.parse_args()

    tables, log = clean(Path(a.raw))
    with psycopg2.connect(a.dsn) as conn, conn.cursor() as cur:
        cur.execute((ROOT / "sql" / "schema.sql").read_text())
        for name in LOAD_ORDER:
            copy_df(cur, name, tables[name])
        for row in log:
            cur.execute("INSERT INTO scm.etl_issue_log (source_file, issue_type, rows_affected, action_taken) "
                        "VALUES (%s,%s,%s,%s)", row)
        cur.execute("SELECT relname, n_live_tup FROM pg_stat_user_tables WHERE schemaname='scm' ORDER BY relname")
    with psycopg2.connect(a.dsn) as conn, conn.cursor() as cur:
        for name in LOAD_ORDER:
            cur.execute(f"SELECT count(*) FROM scm.{name}")
            print(f"{name:20s} {cur.fetchone()[0]:>7,d}")
    print("\nETL issue log:")
    for r in log:
        print(f"  {r[0]:24s} {r[1]:38s} {r[2]:>4d}  -> {r[3]}")


if __name__ == "__main__":
    main()
