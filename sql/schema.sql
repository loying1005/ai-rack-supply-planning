-- FII-style AI rack material planning: PostgreSQL schema
-- All data is SIMULATED. See docs/assumptions.md for what is evidence and what is scenario.

DROP SCHEMA IF EXISTS scm CASCADE;
CREATE SCHEMA scm;
SET search_path TO scm;

-- ---------- Dimensions ----------
CREATE TABLE dim_week (
    week_no      INT PRIMARY KEY,          -- 1..26 = analysis window (2026 Q3-Q4); <=0 = warm-up
    week_start   DATE NOT NULL,
    fiscal_qtr   TEXT NOT NULL,            -- e.g. 2026Q3
    is_warmup    BOOLEAN NOT NULL
);

CREATE TABLE dim_product (
    product_id   TEXT PRIMARY KEY,         -- GB300 | VR
    description  TEXT NOT NULL,
    spec_source  TEXT NOT NULL
);

CREATE TABLE dim_supplier (
    supplier_id  TEXT PRIMARY KEY,         -- fictitious: SUP-A, SUP-B ...
    supplier_name TEXT NOT NULL,
    supplier_type TEXT NOT NULL            -- nvidia | third_party
);

CREATE TABLE dim_part (
    part_id          TEXT PRIMARY KEY,
    description      TEXT NOT NULL,
    product_scope    TEXT NOT NULL,        -- GB300 | VR | SHARED
    supply_type      TEXT NOT NULL CHECK (supply_type IN ('nvidia_supplied','nvidia_specified','purchased','in_house')),
    supply_type_basis TEXT NOT NULL,
    supplier_id      TEXT REFERENCES dim_supplier(supplier_id),
    lead_time_weeks  INT,
    lead_time_basis  TEXT NOT NULL,        -- evidence id (F2/F3/F4) or 'scenario'
    unit_cost_usd    NUMERIC(12,2),        -- NULL when no public evidence (J11)
    unit_cost_basis  TEXT,
    is_active_from_week INT,               -- ECO cut-in for rev B parts
    is_active_to_week   INT                -- ECO cut-out for rev A parts
);

-- Multi-level BOM; qty_per_parent as in NVIDIA / Lenovo specs
CREATE TABLE bom (
    product_id     TEXT REFERENCES dim_product(product_id),
    parent_id      TEXT NOT NULL,
    child_id       TEXT NOT NULL REFERENCES dim_part(part_id),
    bom_level      INT NOT NULL,
    qty_per_parent INT NOT NULL CHECK (qty_per_parent > 0),
    qty_per_rack   INT NOT NULL CHECK (qty_per_rack > 0),  -- flattened
    PRIMARY KEY (product_id, parent_id, child_id)
);

CREATE TABLE eco_event (
    eco_id        TEXT PRIMARY KEY,
    old_part_id   TEXT REFERENCES dim_part(part_id),
    new_part_id   TEXT REFERENCES dim_part(part_id),
    announce_week INT NOT NULL,
    cut_in_week   INT NOT NULL
);

-- ---------- Demand ----------
-- One row per (forecast version, target week, product). Drives the waterfall.
CREATE TABLE forecast (
    version_week INT NOT NULL,
    target_week  INT NOT NULL,
    product_id   TEXT REFERENCES dim_product(product_id),
    qty_racks    INT NOT NULL CHECK (qty_racks >= 0),
    PRIMARY KEY (version_week, target_week, product_id),
    CHECK (target_week >= version_week)
);

-- Firm customer orders (the forecast frozen at the due week)
CREATE TABLE customer_order (
    due_week   INT NOT NULL,
    product_id TEXT REFERENCES dim_product(product_id),
    customer_id TEXT NOT NULL,             -- fictitious
    qty_racks  INT NOT NULL CHECK (qty_racks >= 0),
    PRIMARY KEY (due_week, product_id)
);

-- ---------- Supply ----------
CREATE TABLE purchase_order (
    po_id         TEXT PRIMARY KEY,
    part_id       TEXT NOT NULL REFERENCES dim_part(part_id),
    supplier_id   TEXT NOT NULL REFERENCES dim_supplier(supplier_id),
    order_week    INT NOT NULL,
    order_date    DATE NOT NULL,
    promised_week INT NOT NULL,
    qty_ordered   INT NOT NULL CHECK (qty_ordered > 0),
    status        TEXT NOT NULL CHECK (status IN ('open','closed','cancelled'))
);

CREATE TABLE receipt (
    receipt_id   TEXT PRIMARY KEY,
    po_id        TEXT NOT NULL REFERENCES purchase_order(po_id),
    part_id      TEXT NOT NULL REFERENCES dim_part(part_id),
    receipt_week INT NOT NULL,
    qty_received INT NOT NULL CHECK (qty_received > 0)
);

-- ---------- Inventory (two systems) ----------
-- ERP = book inventory (SAP-like); MES = shop-floor / physical record
CREATE TABLE inventory_erp (
    week_no   INT NOT NULL,       -- end-of-week snapshot
    part_id   TEXT NOT NULL REFERENCES dim_part(part_id),
    location  TEXT NOT NULL,      -- fictitious storage locations: PLT1-RAW, PLT1-WIP
    qty_on_hand INT NOT NULL,
    PRIMARY KEY (week_no, part_id, location)
);

CREATE TABLE inventory_mes (
    week_no   INT NOT NULL,
    part_id   TEXT NOT NULL REFERENCES dim_part(part_id),
    location  TEXT NOT NULL,
    qty_on_hand INT NOT NULL,
    PRIMARY KEY (week_no, part_id, location)
);

-- ---------- Production, test, bonepile, shipment ----------
CREATE TABLE production_week (
    week_no        INT NOT NULL,
    product_id     TEXT REFERENCES dim_product(product_id),
    build_target   INT NOT NULL,   -- open demand the plant tried to build
    ctb_racks      INT NOT NULL,   -- clear-to-build from material at start of week
    capacity_left  INT NOT NULL,
    racks_built    INT NOT NULL,
    gating_part_id TEXT,           -- material constraint when ctb < target
    PRIMARY KEY (week_no, product_id)
);

CREATE TABLE rack_unit (
    rack_serial  TEXT PRIMARY KEY,
    product_id   TEXT REFERENCES dim_product(product_id),
    build_week   INT NOT NULL,
    first_test   TEXT NOT NULL CHECK (first_test IN ('pass','fail'))
);

CREATE TABLE bonepile (
    rack_serial  TEXT PRIMARY KEY REFERENCES rack_unit(rack_serial),
    enter_week   INT NOT NULL,
    exit_week    INT,                    -- NULL = still in bonepile at end of window
    disposition  TEXT CHECK (disposition IN ('repaired','scrapped') OR disposition IS NULL)
);

CREATE TABLE shipment (
    rack_serial  TEXT PRIMARY KEY REFERENCES rack_unit(rack_serial),
    product_id   TEXT REFERENCES dim_product(product_id),
    ship_week    INT NOT NULL
);

-- ---------- Metadata ----------
CREATE TABLE scenario_parameter (
    param_name TEXT PRIMARY KEY,
    param_value TEXT NOT NULL,
    param_type TEXT NOT NULL,      -- fact | evidence_range | scenario | decision | method
    evidence_ref TEXT NOT NULL
);

CREATE TABLE etl_issue_log (
    issue_id   SERIAL PRIMARY KEY,
    source_file TEXT NOT NULL,
    issue_type TEXT NOT NULL,
    rows_affected INT NOT NULL,
    action_taken TEXT NOT NULL
);
