# AI Rack Material Planning & Clear-to-Build Control Tower

**A simulated AI-rack plant building NVIDIA GB300 and Vera Rubin NVL72 racks in parallel. It runs the weekly cycle of a material planner and a data analyst: forecast review, MRP, clear-to-build, shortage recovery, E&O, ERP/MES reconciliation and bonepile tracking.**

> **All operating data in this repository is simulated.** The rack bills of materials follow public NVIDIA and Lenovo specifications. Every other number is either taken from a cited public source or run as an explicitly labelled scenario parameter. Nothing here is Foxconn, FII or NVIDIA internal data. See [`docs/assumptions.md`](docs/assumptions.md).

---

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

- **Two product lines in parallel.** Foxconn has said Vera Rubin finishes validation in Q3 2026 and ramps from Q4, while GB-series demand stays stable into 2027. The simulation covers 2026 Q3-Q4 (26 weeks) with a mature line (GB300) and a new-product ramp (VR).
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
createdb fii_scm
python src/generate_data.py --scenario mid        # -> data/raw/
python src/etl_load.py --dsn "dbname=fii_scm"     # schema + clean load
python tests/validate.py --dsn "dbname=fii_scm"   # 11 checks
psql -d fii_scm -f sql/queries/01_ctb_weekly.sql
```

Both `etl_load.py` and `validate.py` also read the connection string from the `PG_DSN` environment variable when `--dsn` is not given (e.g. `export PG_DSN="host=localhost user=postgres password=... dbname=fii_scm"`); otherwise they default to `host=/tmp user=postgres dbname=fii_scm`.

## Roadmap

- [x] Week 1: data model, simulation, ETL, SQL queries, validation
- [ ] Week 2: Excel planning workbook (weekly CTB report, forecast waterfall, shortage recovery plan, E&O)
- [ ] Week 3: Tableau dashboard (executive KPIs, shortage & recovery, inventory health) + one-at-a-time sensitivity analysis
- [ ] Week 4 (optional): Power BI on a real public supply-chain dataset

## Tools

Python (pandas, NumPy), PostgreSQL 16, SQL (CTEs, window functions), Excel, Tableau, Git
