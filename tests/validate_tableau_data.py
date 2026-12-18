"""
Checks for the week 3 Tableau data sources (tableau/data/*.csv).

1. The KPIs in src/sensitivity.py use the same definitions as the SQL queries.

Runs the base case (all mid, the configured random seed) through sensitivity.kpis() and compares each KPI,
per product and in total, with the same KPI computed from the SQL query results in PostgreSQL.
The database must hold the mid scenario (python src/generate_data.py --scenario mid && python src/etl_load.py).
2. sensitivity_summary.csv covers every parameter x level x product x KPI.
3. The dashboard extracts from src/export_for_tableau.py are complete and consistent with the SQL queries.

Usage:  python tests/validate_tableau_data.py [--dsn "..."]
"""
import argparse
import os
import sys
from pathlib import Path

import pandas as pd
import psycopg2
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import generate_data as g          # noqa: E402
import sensitivity as sens          # noqa: E402
from export_for_excel import statements, run   # noqa: E402

results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f"  ({detail})" if detail else ""))


def sql_kpis(cur) -> dict:
    q = lambda f: run(cur, statements(ROOT / "sql" / "queries" / f)[0])
    k8 = q("08_kpi_weekly.sql")
    k1 = q("01_ctb_weekly.sql")
    k5 = q("05_excess_obsolete.sql")
    for c in ["racks_due", "otd_pct", "build_target", "ctb_racks", "backlog_racks"]:
        k8[c] = pd.to_numeric(k8[c])
    k8["on_time"] = (k8.otd_pct.fillna(0) * k8.racks_due / 100).round()
    k8["ctb_capped"] = k8[["ctb_racks", "build_target"]].min(axis=1)
    hpm = run(cur, """SELECT p.product_scope, SUM(m.qty_on_hand * p.unit_cost_usd) / 26 / 1e6 AS usd_m
                      FROM inventory_mes m JOIN dim_part p USING (part_id)
                      WHERE m.week_no BETWEEN 1 AND 26 AND p.unit_cost_usd IS NOT NULL GROUP BY 1""")
    parts = run(cur, "SELECT part_id, product_scope FROM dim_part")
    k5 = k5.drop(columns="product_scope").merge(parts, on="part_id")
    for c in ["eo_units", "qty_on_hand"]:
        k5[c] = pd.to_numeric(k5[c])

    out = {}
    for p in ["GB300", "VR", "All"]:
        src = ["GB300", "VR"] if p == "All" else [p]
        a = k8[k8.product_id.isin(src)]
        b = k1[k1.product_id.isin(src)]
        e = k5 if p == "All" else k5[k5.product_scope == p]
        out[p] = dict(
            otd_pct=100 * a.on_time.sum() / a.racks_due.sum(),
            ctb_attainment_pct=100 * a.ctb_capped.sum() / a.build_target.sum(),
            gated_weeks=int(b.gating_part.notna().sum()),
            backlog_end_pct=100 * a[a.week_no == 26].backlog_racks.sum() / a.racks_due.sum(),
            hpm_inventory_usd_m=float(pd.to_numeric(hpm[hpm.product_scope.isin(src)].usd_m).sum()),
            eo_units=float(e.eo_units.sum()),
        )
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("PG_DSN", "host=/tmp user=postgres dbname=rack_scm"))
    a = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config" / "parameters.yaml").read_text())

    with psycopg2.connect(a.dsn) as conn, conn.cursor() as cur:
        cur.execute("SET search_path TO scm")
        sc = run(cur, "SELECT param_value FROM scenario_parameter WHERE param_name = 'scenario'").iloc[0, 0]
        if sc != "mid":
            raise SystemExit(f"Database holds scenario '{sc}'; load 'mid' first.")
        want = sql_kpis(cur)

    sim, out = g.run(cfg, "mid")
    got = sens.kpis(sim, out)
    for kpi in sens.KPIS:
        diffs = {p: (round(got[p][kpi], 3), round(want[p][kpi], 3)) for p in want}
        ok = all(abs(x - y) <= 0.01 for x, y in diffs.values())
        check(f"Python = SQL: {kpi}", ok, ", ".join(f"{p} {x} vs {y}" for p, (x, y) in diffs.items()))

    f = ROOT / "tableau" / "data" / "sensitivity_summary.csv"
    if f.exists():
        s = pd.read_csv(f)
        n_exp = (1 + 2 * len(sens.PARAMS)) * 3 * len(sens.KPIS)
        check("sensitivity_summary.csv has every parameter x level x product x KPI", len(s) == n_exp,
              f"{len(s)} rows, expected {n_exp}")
        base = s[(s.param == "base") & (s["product"] == "All")].set_index("kpi")["mean"]
        check("Base case is centred on the published mid run",
              abs(base["otd_pct"] - got["All"]["otd_pct"]) < 15, f"mean OTD {base['otd_pct']:.1f} vs seed run "
              f"{got['All']['otd_pct']:.1f}")
        check("Base rows have zero delta", (s[s.param == "base"].delta_vs_base.abs() < 1e-9).all())
    else:
        check("tableau/data/sensitivity_summary.csv exists (run src/sensitivity.py)", False)

    data = ROOT / "tableau" / "data"
    expected = ["kpi_weekly", "ctb_weekly", "ctb_part_availability", "shortage_list", "supplier_otd",
                "excess_obsolete", "erp_mes_gaps", "erp_mes_root_causes", "bonepile_weekly",
                "inventory_health_weekly", "parts", "sensitivity_summary", "sensitivity_runs", "safety_stock_curve"]
    missing = [n for n in expected if not (data / f"{n}.csv").exists()]
    check("All 14 Tableau data sources exist", not missing, f"missing {missing}" if missing else "")
    if missing:
        return finish()
    t = {n: pd.read_csv(data / f"{n}.csv") for n in expected}
    check("Weekly tables cover weeks 1-26 x 2 products",
          all(len(t[n]) == 52 and set(t[n].week_no) == set(range(1, 27)) for n in ["kpi_weekly", "ctb_weekly"]))
    ih, eo = t["inventory_health_weekly"], t["excess_obsolete"]
    m = ih[ih.week_no == 26].merge(eo, on="part_id", suffixes=("", "_q5"))
    same = ((m.weeks_of_cover.fillna(-1) - m.weeks_of_cover_q5.fillna(-1)).abs() < 0.051).all()
    check("Inventory health at week 26 = Q5 weeks of cover", same and len(m) == len(eo), f"{len(m)} parts compared")
    gap = ih[ih.erp_minus_mes != 0][["week_no", "part_id"]].drop_duplicates()
    q6 = t["erp_mes_gaps"]
    q6 = q6[q6.week_no.between(1, 26)]
    check("Every net ERP-MES gap in inventory health is listed by Q6",
          set(map(tuple, gap.values)) <= set(map(tuple, q6[["week_no", "part_id"]].values)),
          f"{len(gap)} part-weeks with a net gap, {len(q6)} Q6 rows")
    statuses = {"Below safety stock", "Watch (< 2x safety stock)", "Healthy", "No forward demand"}
    check("Cover status uses the four defined labels", set(ih.cover_status) <= statuses)
    check("Every part in the extracts is in parts.csv",
          set(ih.part_id) | set(t["shortage_list"].part_id) <= set(t["parts"].part_id))
    check("Safety stock curve covers 0-6 weeks x 3 products", len(t["safety_stock_curve"]) == 21)
    return finish()


def finish():
    print(f"\n{sum(results)}/{len(results)} checks passed")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
