"""
Export the data sources for the Tableau dashboards (tableau/data/*.csv).

Every table comes from SQL against the loaded database (the mid scenario), using the same query files as
the Excel workbook plus sql/tableau/*.sql. Tables are shaped for Tableau: one grain per file, readable
labels joined in (part description, supplier name), no merged headers. The sensitivity tables are written
by src/sensitivity.py, not here.

  kpi_weekly.csv               Q8  week x product: OTD, backlog, CTB attainment, first-pass yield
  ctb_weekly.csv               Q1  week x product: demand, CTB, built, racks short, gating part
  ctb_part_availability.csv    Q1  week x product x part: available, qty per rack, racks supported, demand
  shortage_list.csv            Q2  as-of week x part: first short week, shortage qty, past-due POs (weeks 1-26)
  supplier_otd.csv             Q4  supplier: OTD by line and by quantity
  excess_obsolete.csv          Q5  part: E&O class and units at week 26
  erp_mes_gaps.csv             Q6  week x part where ERP <> MES
  erp_mes_root_causes.csv      Q6  part x episode: likely root cause
  bonepile_weekly.csv          Q7  week x product: into / out of / in bonepile
  inventory_health_weekly.csv  sql/tableau/inventory_health_weekly.sql: week x part weeks of cover vs safety stock
  parts.csv                    part master with supplier name

Usage:  python src/export_for_tableau.py [--dsn "..."] [--out tableau/data]
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

import pandas as pd
import psycopg2

from export_for_excel import QDIR, ctb_parts_sql, run, shortage_all_weeks, statements

ROOT = Path(__file__).resolve().parents[1]
TDIR = ROOT / "sql" / "tableau"

PARTS_SQL = """SELECT p.part_id, p.description, p.product_scope, p.supply_type, p.supplier_id, s.supplier_name,
                      p.lead_time_weeks, p.lead_time_basis, p.unit_cost_usd, p.is_active_from_week, p.is_active_to_week
               FROM dim_part p LEFT JOIN dim_supplier s USING (supplier_id)
               WHERE p.supply_type <> 'in_house' ORDER BY p.part_id"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("PG_DSN", "host=/tmp user=postgres dbname=rack_scm"))
    ap.add_argument("--out", default=str(ROOT / "tableau" / "data"))
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    one = lambda cur, f, i=0: run(cur, statements(QDIR / f)[i])

    with psycopg2.connect(a.dsn) as conn, conn.cursor() as cur:
        cur.execute("SET search_path TO scm")
        scenario = run(cur, "SELECT param_value FROM scenario_parameter WHERE param_name = 'scenario'").iloc[0, 0]
        if scenario != "mid":
            raise SystemExit(f"Database holds scenario '{scenario}'; the dashboards are built from 'mid'.")

        parts = run(cur, PARTS_SQL)
        desc = parts[["part_id", "description", "supplier_name"]]
        t = {}
        t["kpi_weekly"] = one(cur, "08_kpi_weekly.sql").merge(
            desc.rename(columns={"part_id": "gating_part_id", "description": "gating_part_description"})
            .drop(columns="supplier_name"), on="gating_part_id", how="left")
        t["ctb_weekly"] = one(cur, "01_ctb_weekly.sql").merge(
            desc.rename(columns={"part_id": "gating_part", "description": "gating_part_description",
                                 "supplier_name": "gating_part_supplier"}), on="gating_part", how="left")
        ctbp = run(cur, ctb_parts_sql())
        ctbp["racks_supported"] = pd.to_numeric(ctbp.available) // pd.to_numeric(ctbp.qty_per_rack)
        t["ctb_part_availability"] = ctbp.merge(desc, on="part_id", how="left").merge(
            t["ctb_weekly"][["week_no", "product_id", "demand_to_build"]], on=["week_no", "product_id"], how="left")
        t["shortage_list"] = shortage_all_weeks(cur).merge(desc[["part_id", "supplier_name"]], on="part_id", how="left")
        t["supplier_otd"] = one(cur, "04_supplier_otd.sql")
        t["excess_obsolete"] = one(cur, "05_excess_obsolete.sql")
        t["erp_mes_gaps"] = one(cur, "06_erp_mes_reconciliation.sql", 0)
        t["erp_mes_root_causes"] = one(cur, "06_erp_mes_reconciliation.sql", 1)
        t["bonepile_weekly"] = one(cur, "07_bonepile.sql", 0)
        t["inventory_health_weekly"] = run(cur, statements(TDIR / "inventory_health_weekly.sql")[0]).merge(
            desc[["part_id", "supplier_name"]], on="part_id", how="left")
        t["parts"] = parts

    for name, df in t.items():
        df.to_csv(out / f"{name}.csv", index=False)
        print(f"  {name + '.csv':32s} {len(df):6d} rows")
    print(f"Wrote {len(t)} files to {out}")


if __name__ == "__main__":
    main()
