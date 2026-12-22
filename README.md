# AI Rack Material Planning & Clear-to-Build Control Tower

**A simulated AI-rack plant building NVIDIA GB300 and Vera Rubin NVL72 racks in parallel. It runs the weekly cycle of a material planner and a data analyst: forecast review, MRP, clear-to-build, shortage recovery, E&O, ERP/MES reconciliation and bonepile tracking.**

> **All operating data in this repository is simulated.** The rack bills of materials follow public NVIDIA and Lenovo specifications. Every other number is either taken from a cited public source or run as an explicitly labelled scenario parameter. See [`docs/assumptions.md`](docs/assumptions.md).

---

## The scenario (fictional)

**Ridgeline Compute Systems** is a fictional U.S. contract manufacturer that assembles and tests liquid-cooled NVIDIA NVL72 racks for hyperscale and AI-lab customers. Its single plant runs a mature GB300 NVL72 line while a second line ramps Vera Rubin NVL72 in the second half of 2026. The company, plant, customers, suppliers and all operating data are invented; only the rack hardware and the industry timeline come from public sources.

## The business questions

Every week the plant has to answer:

| # | Question | Where |
|---|---|---|
| 1 | How many racks can we build this week, and which part is gating? | `sql/queries/01_ctb_weekly.sql` |
| 2 | Which parts will run short in the next 8 weeks, and what can we expedite? | `02_shortage_list.sql` |
| 3 | How much does the customer forecast move, and how far out can we trust it? | `03_forecast_waterfall.sql` |
| 4 | Which suppliers deliver late, and by how much? | `04_supplier_otd.sql` |
| 5 | What inventory is excess or obsolete after an engineering change? | `05_excess_obsolete.sql` |
| 6 | Why do ERP and MES inventory disagree? | `06_erp_mes_reconciliation.sql` |
| 7 | How many racks sit in the bonepile, and for how long? | `07_bonepile.sql` |
| 8 | Weekly KPIs: OTD, backlog, CTB attainment, first-pass yield | `08_kpi_weekly.sql` |

## Why this setup

- **Two product lines in parallel.** NVIDIA has said Vera Rubin production shipments start in Q3 2026 and keep ramping into Q4, while GB300 NVL72 demand stays strong (Blackwell and Rubin revenue is expected through 2027). The simulation covers 2026 Q3-Q4 (26 weeks) with a mature line (GB300) and a new-product ramp (VR).
- **Real rack structure.** 18 compute trays, 9 NVLink switch trays, 8 x 33 kW (GB300) vs 4 x 110 kW (VR) power shelves, per NVIDIA reference architectures. The only part shared across generations is the SN2201 management switch (same model number in both Lenovo product guides). All other shared-part assumptions were dropped for lack of evidence.
- **Three supply types.** Purchased, NVIDIA-specified, and NVIDIA-supplied (allocated) material behave differently in the shortage analysis.

## Pipeline

```
config/parameters.yaml  ─┐
config/parts.csv (BOM)  ─┼─> src/generate_data.py ──> data/raw/*.csv ──> src/etl_load.py ──> PostgreSQL (schema scm)
                          │    week-by-week simulation    (with injected      (cleans + logs      │
                          │                                data-quality issues) every fix)          ├─> sql/queries/01-08
                          │                                                                         └─> tests/validate.py
```

The simulation runs a 24-week warm-up (to build a realistic open-PO pipeline) plus the 26-week analysis window. Each week:

1. Supplier receipts arrive (on time, late, or partial NVIDIA allocation)
2. Bonepile repairs finish: ship or scrap
3. Build: clear-to-build check -> consume parts -> first-pass test -> ship or send to bonepile
4. The planner runs MRP on that week's forecast version and places POs
5. End-of-week inventory snapshot (MES = physical, ERP = book)

## Data model (PostgreSQL)

| Area | Tables |
|---|---|
| Master data | `dim_week`, `dim_product`, `dim_supplier`, `dim_part`, `bom`, `eco_event` |
| Demand | `forecast` (version week x target week), `customer_order` |
| Supply | `purchase_order`, `receipt` |
| Inventory | `inventory_erp`, `inventory_mes` (two systems, deliberately not always equal) |
| Operations | `production_week`, `rack_unit`, `bonepile`, `shipment` |
| Metadata | `scenario_parameter`, `etl_issue_log` |

## Deliberately injected problems

The raw extracts contain problems a real analyst has to catch. The ETL and the queries find all of them, and `tests/validate.py` checks the results against an answer key.

| Problem | Caught by |
|---|---|
| Duplicate receipt rows, mixed date formats, missing supplier IDs | `etl_load.py` -> `scm.etl_issue_log` |
| Physical scrap never posted in ERP | Query 6 |
| Goods received but posted late in ERP | Query 6 |
| Stock booked to the wrong storage location | Query 6 |

## Validation

`python tests/validate.py` runs 11 checks, including:
- BOM quantities match the NVIDIA / Lenovo specs (e.g. 144 ConnectX-9 SuperNICs per VR rack)
- Inventory flow balances for every part-week (start + receipts - consumption - scrap = end)
- No negative stock, no over-receipt, no shipping ahead of orders
- ETL and reconciliation results match the injected answer key

All checks pass for the low, mid and high scenarios.

## Evidence vs scenario

Every parameter in `config/parameters.yaml` is typed:

| Type | Meaning | Example |
|---|---|---|
| fact | From a public source | Window = 2026 Q3-Q4; GB300 demand flat |
| evidence_range | Published range | CDU lead time 20-26 weeks; manifolds 18-24 weeks |
| scenario | **No public evidence**, so it is run at low / mid / high | Weekly volume, forecast volatility, test yield, supplier OTD |
| decision | The planner's own policy | Safety stock weeks, E&O aging buckets |
| method | Modelling simplification | Lot-for-lot ordering, single sourcing |

**Known limitations**: no MOQ (E&O understated), single sourcing (shortages overstated), single site, weekly buckets. Full list in [`docs/assumptions.md`](docs/assumptions.md).

## Run it

```bash
pip install pandas numpy pyyaml psycopg2-binary
createdb rack_scm
python src/generate_data.py --scenario mid        # -> data/raw/
python src/etl_load.py --dsn "dbname=rack_scm"     # schema + clean load
python tests/validate.py --dsn "dbname=rack_scm"   # 11 checks
psql -d rack_scm -f sql/queries/01_ctb_weekly.sql
```

Both `etl_load.py` and `validate.py` also read the connection string from the `PG_DSN` environment variable when `--dsn` is not given (e.g. `export PG_DSN="host=localhost user=postgres password=... dbname=rack_scm"`); otherwise they default to `host=/tmp user=postgres dbname=rack_scm`.

## Excel planning workbook (week 2)

`excel/AI_Rack_Material_Planning.xlsx` is the workbook a material planner would open every week. Every number on a report sheet is an Excel formula (XLOOKUP, SUMIFS, MINIFS, COUNTIFS, FILTER, SORTBY, SEQUENCE) over `Data_` sheets that hold the query results; light-yellow cells are the only inputs (drop-downs and the recovery plan). One labelled constant is typed in: the 13-week coverage horizon on Inventory_Health, copied from `sql/queries/05_excess_obsolete.sql`. Needs Excel 365 / 2021+.

| Sheet | What it does |
|---|---|
| Cover | Purpose, how to use, sheet directory with links, data sources. |
| CTB_Report | Pick a week and product: demand, clear-to-build, racks built, racks short, gating part, and the top 5 constraining parts (available, qty per rack, racks supported), plus a 26-week view and chart. |
| Forecast_Waterfall | Version week x target week matrix (target weeks 14-26) with a per-column colour scale, first forecast vs final order per target week, and MAPE by weeks out with a line chart. |
| Shortage_Recovery | Pick a base week: parts projected short in the next 8 weeks, first short week, shortage qty, past-due PO lines and qty, next PO week; plus a recovery action log (action, owner, date, status drop-downs). |
| EO_Analysis | Obsolete / excess / ok by part with units, USD only where a public cost exists, weeks of cover; ECO-driven obsolete stock highlighted. Lot-for-lot ordering (no MOQ data) means E&O is understated. |
| Inventory_Health | Weeks of cover per part vs safety stock: red below safety stock, yellow between 1x and 2x. |
| Supplier_Scorecard | On-time delivery by PO line vs by quantity per supplier, why NVIDIA's two numbers differ, and a pivot table cross-check. |
| Weekly_KPI | Weekly OTD, backlog, CTB attainment and first-pass yield for GB300 and VR, with line charts. |
| Data_* | Query results and base tables exported from PostgreSQL (imported values, a few helper formula columns). |

Rebuild and check it:

```bash
pip install openpyxl                                   # plus the packages above
python src/export_for_excel.py                         # runs sql/queries/ -> excel/data/*.csv (uses PG_DSN)
python src/build_workbook.py --soffice soffice         # builds the .xlsx; --soffice also stores calculated values
python tests/validate_workbook.py --soffice soffice     # 25 checks: no errors, formulas, results = SQL
```

The validation recalculates the workbook in LibreOffice (24.8 or later, for XLOOKUP / FILTER / SORTBY), scans every sheet for `#REF!`, `#N/A`, `#VALUE!`, `#NAME?`, and compares formula results with the SQL queries at several drop-down selections.

## Tableau dashboards and sensitivity analysis (week 3)

**Sensitivity analysis.** Most operating parameters have no public evidence, so `src/sensitivity.py` tests which of them change the answer. One parameter at a time moves to its low and high value (everything else at mid), each setting runs on the same 30 random seeds, and the effect is the average paired change against the base case; effects smaller than 2 standard errors are reported as noise. Full results: [`docs/sensitivity_analysis.md`](docs/sensitivity_analysis.md).

| Finding | Evidence (change in on-time delivery vs base 65.8%) |
|---|---|
| Safety stock is the biggest lever, and it is a planner decision | 1 week instead of 2: -36.5 pts; 4 weeks: +10.5 pts |
| Above 3 weeks, extra safety stock buys little | 3 to 4 weeks: +1.1 pts for about $54m more processor-board inventory |
| Test yield and bonepile time hurt delivery but not clear-to-build | Low yield: -16.4 pts OTD, only -3.0 pts CTB |
| Supplier lateness matters, lead-time length does not | Supplier on-time 0.70: -12.9 pts; lead times 8 vs 16 weeks: within noise |
| Conclusions do not depend on the volume guess | GB300 10 vs 40 racks/week: within noise on every ratio |

**Tableau.** `src/export_for_tableau.py` exports the SQL results (plus `sql/tableau/inventory_health_weekly.sql`) to `tableau/data/`. [`tableau/README.md`](tableau/README.md) is a step-by-step build guide with every calculated field and the numbers each view should show. Two dashboards are published on Tableau Public: **[AI Rack Supply Planning Dashboards](https://public.tableau.com/app/profile/loyingwu/viz/AI_Rack_Supply_Planning_Dashboards/ExecutiveKPIs)**

- **Executive KPIs**: weekly on-time delivery, clear-to-build attainment and first-pass test yield for GB300 and Vera Rubin.
- **Shortage & Recovery**: the gating part each week, projected shortages, and past-due POs to expedite or pull in. Example: in week 18 the GB300 power supply (GB3-PSU) gates the build at 17 racks vs 18 needed; the projected shortage peaks at 312 units, and 2,200 past-due units could cover it if expedited.

The guide also covers two more dashboards (Inventory Health, Sensitivity) that are not built yet.

```bash
python src/export_for_tableau.py          # tableau/data/*.csv from the SQL queries (uses PG_DSN)
python src/sensitivity.py                 # 27 settings x 30 seeds + safety stock curve (~1 minute)
python tests/validate_tableau_data.py     # 16 checks: Python KPIs = SQL, extracts complete and consistent
```

## Showcase page

`docs/index.html` is a one-page summary of the project with interactive charts and the embedded Tableau dashboards (clear-to-build by week, sensitivity tornado, safety-stock trade-off, ERP/MES root causes). It reads `docs/assets/data.js`, which `src/build_site.py` generates from `tableau/data/*.csv`, so no number on the page is typed by hand. Published with GitHub Pages from the `docs/` folder on `main`.

```bash
python src/build_site.py                  # refresh docs/assets/data.js after re-running the exports
```

## Roadmap

- [x] Week 1: data model, simulation, ETL, SQL queries, validation
- [x] Week 2: Excel planning workbook (weekly CTB report, forecast waterfall, shortage recovery plan, E&O)
- [x] Week 3: one-at-a-time sensitivity analysis, Tableau data sources and dashboard build guide (executive KPIs, shortage & recovery, inventory health, sensitivity)
- [x] Week 3b: publish the Executive KPIs and Shortage & Recovery dashboards on Tableau Public
- [ ] Optional: Inventory Health and Sensitivity dashboards
- [x] Showcase page (GitHub Pages)
- [ ] Week 4 (optional): Power BI on a real public supply-chain dataset

## Tools

Python (pandas, NumPy), PostgreSQL 16, SQL (CTEs, window functions), Excel, Tableau, Git
