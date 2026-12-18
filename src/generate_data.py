"""
Simulate an AI-rack plant (GB300 + Vera Rubin) week by week and export raw CSV extracts.

ALL OUTPUT IS SIMULATED. Structure (BOM quantities) follows NVIDIA / Lenovo public specs;
operating parameters are evidence ranges or explicitly labelled scenario values.
See config/parameters.yaml and docs/assumptions.md.

Weekly order of events (start -> end of week):
  1. supplier receipts arrive
  2. bonepile repairs finish (ship or scrap)
  3. build racks: CTB check -> consume parts -> first-pass test -> ship passes, fails go to bonepile
  4. planner runs MRP with this week's forecast version and places POs
  5. end-of-week inventory snapshot (MES = physical, ERP = book)

Usage:  python src/generate_data.py [--scenario low|mid|high] [--out data/raw]
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[1]
PRODUCTS = ["GB300", "VR"]


# ---------------------------------------------------------------- config helpers
def pick(entry, scenario):
    """Return the value for the active scenario from a {low,mid,high} dict, or the value itself."""
    if isinstance(entry, dict) and scenario in entry:
        return entry[scenario]
    return entry


@dataclass
class Part:
    part_id: str
    description: str
    scope: str
    supply_type: str
    supply_type_basis: str
    lead_time_basis: str
    lead_time: int | None
    unit_cost: float | None
    unit_cost_basis: str | None
    supplier_id: str | None = None
    active_from: int | None = None   # ECO cut-in (rev B)
    active_to: int | None = None     # ECO cut-out (rev A), exclusive
    announce_week: int | None = None  # planner learns about the ECO in this week


@dataclass
class Sim:
    cfg: dict
    scenario: str
    rng: np.random.Generator
    parts: dict = field(default_factory=dict)
    qty_per_rack: dict = field(default_factory=dict)   # (product, part) -> qty
    bom_rows: list = field(default_factory=list)
    lead_time_level: str | None = None   # low|mid|high for evidence-range lead times; None = same as scenario


# ---------------------------------------------------------------- master data
SUPPLIERS = {
    "SUP-NV": ("NVIDIA (supplier of NVIDIA-supplied material)", "nvidia"),
    "SUP-A": ("Supplier A - networking modules", "third_party"),
    "SUP-B": ("Supplier B - storage", "third_party"),
    "SUP-C": ("Supplier C - cold plates", "third_party"),
    "SUP-D": ("Supplier D - CDU and manifolds", "third_party"),
    "SUP-E": ("Supplier E - power shelves and PSUs", "third_party"),
    "SUP-F": ("Supplier F - busbars", "third_party"),
    "SUP-G": ("Supplier G - chassis and rack frames", "third_party"),
}


def supplier_for(part_id: str, supply_type: str) -> str | None:
    if supply_type == "in_house":
        return None
    if supply_type == "nvidia_supplied":
        return "SUP-NV"
    key = part_id.split("-")[1]
    mapping = {
        "CX8": "SUP-A", "CX9": "SUP-A", "BF3": "SUP-A", "BF4": "SUP-A", "NVSW": "SUP-A", "SN2201": "SUP-A",
        "M2": "SUP-B", "E1S": "SUP-B", "E1SB": "SUP-B",
        "CPL": "SUP-C", "CDU": "SUP-D", "MANI": "SUP-D",
        "PSHELF": "SUP-E", "PSU": "SUP-E", "BUS": "SUP-F", "CHAS": "SUP-G", "FRAME": "SUP-G",
    }
    return mapping[key]


def load_master(sim: Sim):
    cfg, sc = sim.cfg, sim.scenario
    bom = pd.read_csv(ROOT / "config" / "parts.csv")
    default_lt = pick(cfg["supply"]["no_evidence_lead_time_weeks"]["values"], sc)
    lt_col = {"low": "lead_time_low", "mid": "lead_time_mid", "high": "lead_time_high"}[sim.lead_time_level or sc]

    for r in bom.itertuples(index=False):
        if r.part_id in sim.parts:
            continue
        if r.supply_type == "in_house":
            lt = None
        elif r.lead_time_basis == "scenario":
            lt = int(default_lt)
        else:
            lt = int(getattr(r, lt_col))
        sim.parts[r.part_id] = Part(
            part_id=r.part_id, description=r.description, scope=r.product_id,
            supply_type=r.supply_type, supply_type_basis=r.supply_type_basis,
            lead_time_basis=r.lead_time_basis, lead_time=lt,
            unit_cost=None if pd.isna(r.unit_cost_usd) else float(r.unit_cost_usd),
            unit_cost_basis=None if pd.isna(r.unit_cost_basis) else r.unit_cost_basis,
            supplier_id=supplier_for(r.part_id, r.supply_type),
        )

    # Flatten the BOM to qty per rack
    rack_of = {"GB300": "GB300-RACK", "VR": "VR-RACK"}
    for prod in PRODUCTS:
        rows = bom[(bom.product_id.isin([prod, "SHARED"])) & (bom.parent.str.startswith(("GB3", "GB300")) if prod == "GB300"
                   else bom.parent.str.startswith(("VR2", "VR-")))]
        parent_qty = {rack_of[prod]: 1}
        for lvl in sorted(rows.bom_level.unique()):
            for r in rows[rows.bom_level == lvl].itertuples(index=False):
                per_rack = parent_qty[r.parent] * int(r.qty_per_parent)
                parent_qty[r.part_id] = per_rack
                sim.bom_rows.append(dict(product_id=prod, parent_id=r.parent, child_id=r.part_id,
                                         bom_level=int(r.bom_level), qty_per_parent=int(r.qty_per_parent),
                                         qty_per_rack=per_rack))
                if sim.parts[r.part_id].supply_type != "in_house":
                    sim.qty_per_rack[(prod, r.part_id)] = per_rack

    # ECO events (scenario count)
    n_eco = int(pick(cfg["eco"]["count"], sc))
    sim.eco = []
    for ev in cfg["eco"]["events"][:n_eco]:
        old, new = sim.parts[ev["old_part"]], sim.parts[ev["new_part"]]
        cut_in = ev["announce_week"] + new.lead_time
        old.active_to, new.active_from = cut_in, cut_in
        old.announce_week = new.announce_week = ev["announce_week"]
        sim.eco.append(dict(eco_id=f"ECO-{len(sim.eco) + 1:02d}", old_part_id=old.part_id,
                            new_part_id=new.part_id, announce_week=ev["announce_week"], cut_in_week=cut_in))
    # rev-B parts that are not activated by an ECO in this scenario are never used
    for p in sim.parts.values():
        if p.part_id.endswith("-B") and p.active_from is None:
            p.active_from = 10 ** 6


def qty(sim: Sim, prod: str, part_id: str, week: int, view_week: int | None = None) -> int:
    """Qty per rack of a part in a given week. view_week = what the planner knew at that time."""
    q = sim.qty_per_rack.get((prod, part_id))
    if q is None:
        # rev-B part inherits its rev-A BOM position
        base = part_id[:-2] if part_id.endswith("-B") else None
        q = sim.qty_per_rack.get((prod, base)) if base else None
        if q is None:
            return 0
    p = sim.parts[part_id]
    known = view_week is None or p.announce_week is None or view_week >= p.announce_week
    if p.active_from is not None and (not known or week < p.active_from):
        return 0
    if p.active_to is not None and known and week >= p.active_to:
        return 0
    return q


# ---------------------------------------------------------------- demand
def plan_base(cfg, sc, prod, t):
    gb = pick(cfg["demand"]["gb300_racks_per_week"]["values"], sc)
    if prod == "GB300":
        return float(gb)
    v = cfg["demand"]["vr_trend"]
    peak = gb * pick(v["peak_ratio_to_gb300"], sc)
    pilot = v["pilot_racks_per_week"]
    if t < v["pilot_start_week"]:
        return 0.0
    if t < v["ramp_start_week"]:
        return float(pilot)
    last = cfg["calendar"]["analysis_weeks"]
    frac = min(1.0, (t - v["ramp_start_week"]) / (last - v["ramp_start_week"]))
    return pilot + (peak - pilot) * frac


def build_forecasts(sim: Sim, first_week, last_week):
    """Each target week starts at the plan 26 weeks out and random-walks to the firm order."""
    cfg, sc, rng = sim.cfg, sim.scenario, sim.rng
    H = cfg["demand"]["forecast_horizon_weeks"]["value"]
    sd_cum = cfg["demand"]["forecast_cumulative_revision_sd"]
    fc = {}  # (prod, version, target) -> int
    for prod in PRODUCTS:
        sd_w = pick(sd_cum["gb300" if prod == "GB300" else "vr"], sc) / math.sqrt(H)
        for t in range(first_week, last_week + H + 1):
            val = plan_base(cfg, sc, prod, t)
            for v in range(t - H, t + 1):
                if v > t - H:
                    val *= max(0.0, 1 + rng.normal(0, sd_w))
                fc[(prod, v, t)] = int(round(val))
    return fc


# ---------------------------------------------------------------- simulation
def run(cfg, scenario, lead_time_level=None):
    rng = np.random.default_rng(cfg["random_seed"])
    sim = Sim(cfg=cfg, scenario=scenario, rng=rng, lead_time_level=lead_time_level)
    load_master(sim)
    sc = scenario

    N = cfg["calendar"]["analysis_weeks"]
    first = 1 - cfg["calendar"]["warmup_weeks"]
    weeks = list(range(first, N + 1))
    H = cfg["demand"]["forecast_horizon_weeks"]["value"]
    fc = build_forecasts(sim, first - H, N)

    yield_ = {p: pick(cfg["operations"]["first_pass_yield"]["gb300" if p == "GB300" else "vr"], sc) for p in PRODUCTS}
    repair_wk = int(pick(cfg["operations"]["bonepile_repair_weeks"]["values"], sc))
    repair_ok = pick(cfg["operations"]["repair_success_rate"]["values"], sc)
    otd = pick(cfg["supply"]["supplier_on_time_rate"]["values"], sc)
    late_opts = cfg["supply"]["late_delivery_weeks"]["values"]
    alloc = pick(cfg["supply"]["nvidia_allocation_rate"]["values"], sc)
    ss_wk = pick(cfg["planning"]["safety_stock_weeks"]["values"], sc)
    gb_scale = pick(cfg["demand"]["gb300_racks_per_week"]["values"], sc)
    vr_peak = gb_scale * pick(cfg["demand"]["vr_trend"]["peak_ratio_to_gb300"], sc)
    cap_total = int(math.floor(pick(cfg["operations"]["weekly_capacity_multiplier"]["values"], sc) * (gb_scale + vr_peak)))

    stocked = [p for p in sim.parts.values() if p.supply_type != "in_house"]

    def gross(part_id, t, view):
        return sum(qty(sim, pr, part_id, t, view) * fc[(pr, view, t)] for pr in PRODUCTS
                   if (pr, view, t) in fc)

    # opening stock: (lead time + safety stock) weeks of the opening plan
    onhand = {}
    for p in stocked:
        wk = [gross(p.part_id, t, first) for t in range(first, first + p.lead_time)]
        avg = sum(wk) / len(wk) if wk else 0
        onhand[p.part_id] = int(round((p.lead_time + ss_wk) * avg))

    pos, receipts, prod_rows, racks, bonepile, ships, inv = [], [], [], [], [], [], []
    open_po_by_part = defaultdict(list)          # planner view: (promised_week, qty)
    arrivals = defaultdict(list)                 # week -> [(po_id, part, qty)]
    shipped = defaultdict(int)
    pending_bp = []                              # [rack_serial, product, exit_week]
    serial_n = defaultdict(int)
    po_n = rc_n = 0
    issues = {"scrap_not_in_erp": [], "receipt_posting_lag": [], "location_mismatch": []}

    # injected physical scrap that ERP never records (answer key: L4)
    scrap_events = {9: ("GB3-PSU", 6), 17: ("VR2-E1S", 8)}

    for w in weeks:
        # 1. receipts
        for po_id, pid, q in arrivals.pop(w, []):
            rc_n += 1
            receipts.append(dict(receipt_id=f"RC-{rc_n:06d}", po_id=po_id, part_id=pid, receipt_week=w, qty_received=q))
            onhand[pid] += q
        for pid in list(open_po_by_part):
            open_po_by_part[pid] = [(pw, q) for pw, q in open_po_by_part[pid] if pw > w]

        if w in scrap_events:
            pid, q = scrap_events[w]
            q = min(q, onhand[pid])
            onhand[pid] -= q
            issues["scrap_not_in_erp"].append(dict(week=w, part_id=pid, qty=q))

        # 2. bonepile exits
        still = []
        for serial, pr, exit_w, rec in pending_bp:
            if exit_w == w:
                ok = rng.random() < repair_ok
                rec["exit_week"], rec["disposition"] = w, "repaired" if ok else "scrapped"
                if ok:
                    ships.append(dict(rack_serial=serial, product_id=pr, ship_week=w))
                    shipped[pr] += 1
            else:
                still.append((serial, pr, exit_w, rec))
        pending_bp = still

        # 3. build
        cap_left = cap_total
        for pr in ["GB300", "VR"]:  # shared-part priority: GB300 first (decision K3)
            due = sum(fc[(pr, t, t)] for t in range(first, w + 1))
            in_bp = sum(1 for _, p2, _, _ in pending_bp if p2 == pr)
            target = max(0, due - shipped[pr] - in_bp)
            needs = {pid: qty(sim, pr, pid, w) for (p2, pid) in sim.qty_per_rack if p2 == pr}
            needs.update({p.part_id: qty(sim, pr, p.part_id, w) for p in stocked if p.part_id.endswith("-B")})
            needs = {k: v for k, v in needs.items() if v > 0}
            ctb_by_part = {pid: onhand[pid] // q for pid, q in needs.items()}
            ctb = min(ctb_by_part.values()) if ctb_by_part else 0
            build = max(0, min(target, ctb, cap_left))
            gating = None
            if ctb < target and ctb <= cap_left:
                gating = min(ctb_by_part, key=lambda k: (ctb_by_part[k], k))
            for pid, q in needs.items():
                onhand[pid] -= build * q
            cap_left -= build
            prod_rows.append(dict(week_no=w, product_id=pr, build_target=target, ctb_racks=ctb,
                                  capacity_left=cap_left + build, racks_built=build, gating_part_id=gating))
            for _ in range(build):
                serial_n[pr] += 1
                serial = f"{'G' if pr == 'GB300' else 'V'}{serial_n[pr]:05d}"
                passed = rng.random() < yield_[pr]
                racks.append(dict(rack_serial=serial, product_id=pr, build_week=w, first_test="pass" if passed else "fail"))
                if passed:
                    ships.append(dict(rack_serial=serial, product_id=pr, ship_week=w))
                    shipped[pr] += 1
                else:
                    rec = dict(rack_serial=serial, enter_week=w, exit_week=None, disposition=None)
                    bonepile.append(rec)
                    pending_bp.append((serial, pr, w + repair_wk, rec))

        # 4. MRP (planner view = forecast version w)
        backlog_now = {}
        for pr in PRODUCTS:
            due = sum(fc[(pr, t, t)] for t in range(first, w + 1))
            backlog_now[pr] = max(0, due - shipped[pr] - sum(1 for _, p2, _, _ in pending_bp if p2 == pr))
        for p in stocked:
            L = p.lead_time
            horizon = range(w + 1, w + L + 1)
            g = [gross(p.part_id, t, w) for t in horizon]
            g[0] += sum(qty(sim, pr, p.part_id, w + 1, w) * backlog_now[pr] for pr in PRODUCTS)
            ss = ss_wk * (sum(g) / len(g))
            incoming = sum(q for pw, q in open_po_by_part[p.part_id] if pw <= w + L)
            projected = onhand[p.part_id] + incoming - sum(g)
            if projected < ss and sum(g) > 0:
                order_q = int(math.ceil(ss - projected))
                po_n += 1
                po_id = f"PO-{po_n:06d}"
                promised = w + L
                pos.append(dict(po_id=po_id, part_id=p.part_id, supplier_id=p.supplier_id, order_week=w,
                                promised_week=promised, qty_ordered=order_q))
                open_po_by_part[p.part_id].append((promised, order_q))
                # supplier performance (realised, unknown to planner)
                if p.supply_type == "nvidia_supplied":
                    remaining, wk = order_q, promised
                    while remaining > 0:
                        if alloc >= 1 or wk - promised >= 3:
                            part_q = remaining          # never slips more than 3 weeks
                        else:
                            part_q = min(remaining, max(1, int(math.floor(remaining * alloc))))
                        arrivals[wk].append((po_id, p.part_id, part_q))
                        remaining -= part_q
                        wk += 1
                else:
                    delay = 0 if rng.random() < otd else int(rng.choice(late_opts))
                    arrivals[promised + delay].append((po_id, p.part_id, order_q))

        # 5. snapshot (MES = physical)
        for p in stocked:
            inv.append(dict(week_no=w, part_id=p.part_id, location="PLT1-RAW", qty_on_hand=onhand[p.part_id]))

    return sim, dict(fc=fc, pos=pos, receipts=receipts, prod_rows=prod_rows, racks=racks, bonepile=bonepile,
                     ships=ships, inv=inv, issues=issues, first=first, N=N, weeks=weeks)


# ---------------------------------------------------------------- ERP view + data-quality issues
def build_erp(out, rng):
    """ERP = MES + injected book errors (answer key kept separately)."""
    mes = pd.DataFrame(out["inv"])
    erp = mes.copy()
    issues = out["issues"]

    # (a) physical scrap never posted in ERP -> ERP stays high from that week on
    for ev in issues["scrap_not_in_erp"]:
        m = (erp.part_id == ev["part_id"]) & (erp.week_no >= ev["week"])
        erp.loc[m, "qty_on_hand"] += ev["qty"]

    # (b) goods received but posted in ERP 2 weeks late -> ERP low for 2 snapshots
    rc = pd.DataFrame(out["receipts"])
    cand = rc[(rc.receipt_week.between(5, 22)) & (~rc.part_id.str.contains("HPM|CART"))]
    for r in cand.sample(3, random_state=7).itertuples(index=False):
        m = (erp.part_id == r.part_id) & (erp.week_no.between(r.receipt_week, r.receipt_week + 1))
        erp.loc[m, "qty_on_hand"] -= r.qty_received
        issues["receipt_posting_lag"].append(dict(receipt_id=r.receipt_id, part_id=r.part_id,
                                                  receipt_week=int(r.receipt_week), qty=int(r.qty_received),
                                                  posted_week=int(r.receipt_week) + 2))

    # (c) stock booked to the wrong storage location (totals agree)
    pid, wk0, moved = "GB3-E1S", 12, 40
    rows = []
    for wk in range(wk0, wk0 + 4):
        m = (erp.part_id == pid) & (erp.week_no == wk)
        q = int(erp.loc[m, "qty_on_hand"].iloc[0])
        mv = min(moved, q)
        erp.loc[m, "qty_on_hand"] = q - mv
        rows.append(dict(week_no=wk, part_id=pid, location="PLT1-WIP", qty_on_hand=mv))
    erp = pd.concat([erp, pd.DataFrame(rows)], ignore_index=True)
    issues["location_mismatch"].append(dict(part_id=pid, weeks=[wk0, wk0 + 3], qty=moved,
                                            erp_location="PLT1-WIP", mes_location="PLT1-RAW"))
    return mes, erp


def week_start(cfg, w):
    d0 = date.fromisoformat(cfg["calendar"]["first_week_start"])
    return d0 + timedelta(weeks=w - 1)


def export(cfg, sim, out, outdir: Path, scenario):
    outdir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(cfg["random_seed"] + 1)
    first, N = out["first"], out["N"]

    # dims
    wk = pd.DataFrame([dict(week_no=w, week_start=week_start(cfg, w),
                            fiscal_qtr=f"{week_start(cfg, w).year}Q{(week_start(cfg, w).month - 1) // 3 + 1}",
                            is_warmup=w <= 0) for w in out["weeks"]])
    wk.to_csv(outdir / "dim_week.csv", index=False)
    pd.DataFrame([dict(product_id="GB300", description="NVIDIA GB300 NVL72 rack", spec_source="NVIDIA RA + Lenovo LP2357"),
                  dict(product_id="VR", description="NVIDIA Vera Rubin NVL72 rack", spec_source="NVIDIA RA + Lenovo LP2527")]
                 ).to_csv(outdir / "dim_product.csv", index=False)
    pd.DataFrame([dict(supplier_id=k, supplier_name=v[0], supplier_type=v[1]) for k, v in SUPPLIERS.items()]
                 ).to_csv(outdir / "dim_supplier.csv", index=False)
    pd.DataFrame([dict(part_id=p.part_id, description=p.description, product_scope=p.scope,
                       supply_type=p.supply_type, supply_type_basis=p.supply_type_basis, supplier_id=p.supplier_id,
                       lead_time_weeks=p.lead_time, lead_time_basis=p.lead_time_basis, unit_cost_usd=p.unit_cost,
                       unit_cost_basis=p.unit_cost_basis,
                       is_active_from_week=p.active_from if p.active_from and p.active_from < 10 ** 6 else None,
                       is_active_to_week=p.active_to) for p in sim.parts.values()]
                 ).astype({"lead_time_weeks": "Int64", "is_active_from_week": "Int64", "is_active_to_week": "Int64"}
                          ).to_csv(outdir / "dim_part.csv", index=False)
    pd.DataFrame(sim.bom_rows).to_csv(outdir / "bom.csv", index=False)
    pd.DataFrame(sim.eco, columns=["eco_id", "old_part_id", "new_part_id", "announce_week", "cut_in_week"]
                 ).to_csv(outdir / "eco_event.csv", index=False)

    # demand
    H = cfg["demand"]["forecast_horizon_weeks"]["value"]
    fc_rows = [dict(version_week=v, target_week=t, product_id=p, qty_racks=q)
               for (p, v, t), q in out["fc"].items() if first <= v <= N and v <= t <= v + H]
    pd.DataFrame(fc_rows).to_csv(outdir / "forecast.csv", index=False)
    pd.DataFrame([dict(due_week=t, product_id=p, customer_id="CUST-A" if p == "GB300" else "CUST-B",
                       qty_racks=out["fc"][(p, t, t)]) for p in PRODUCTS for t in out["weeks"]]
                 ).to_csv(outdir / "customer_order.csv", index=False)

    # purchase orders: status + messy raw extract
    po = pd.DataFrame(out["pos"])
    rc = pd.DataFrame(out["receipts"])
    recv = rc.groupby("po_id").qty_received.sum()
    po["status"] = np.where(po.po_id.map(recv).fillna(0) >= po.qty_ordered, "closed", "open")
    po["order_date"] = [week_start(cfg, w) + timedelta(days=int(rng.integers(0, 5))) for w in po.order_week]
    raw_po = po.copy()
    raw_po["order_date"] = raw_po.order_date.astype(str)
    idx_fmt = raw_po.sample(frac=0.05, random_state=11).index
    raw_po.loc[idx_fmt, "order_date"] = pd.to_datetime(raw_po.loc[idx_fmt, "order_date"]).dt.strftime("%m/%d/%Y")
    idx_sup = raw_po.drop(idx_fmt).sample(frac=0.02, random_state=12).index
    raw_po.loc[idx_sup, "supplier_id"] = ""
    raw_po.to_csv(outdir / "purchase_order_raw.csv", index=False)

    raw_rc = pd.concat([rc, rc.sample(frac=0.015, random_state=13)], ignore_index=True).sample(frac=1, random_state=14)
    raw_rc.to_csv(outdir / "receipt_raw.csv", index=False)

    # inventory
    mes, erp = build_erp(out, rng)
    mes.to_csv(outdir / "inventory_mes.csv", index=False)
    erp.to_csv(outdir / "inventory_erp.csv", index=False)

    # production / test / bonepile / shipments
    pd.DataFrame(out["prod_rows"]).to_csv(outdir / "production_week.csv", index=False)
    pd.DataFrame(out["racks"]).to_csv(outdir / "rack_unit.csv", index=False)
    pd.DataFrame(out["bonepile"]).astype({"exit_week": "Int64"}).to_csv(outdir / "bonepile.csv", index=False)
    pd.DataFrame(out["ships"]).to_csv(outdir / "shipment.csv", index=False)

    # parameters actually used
    params = []
    def add(name, val, typ, ref):
        params.append(dict(param_name=name, param_value=str(val), param_type=typ, evidence_ref=ref))
    d, o, s, pl = cfg["demand"], cfg["operations"], cfg["supply"], cfg["planning"]
    add("scenario", scenario, "method", "J")
    add("gb300_racks_per_week", pick(d["gb300_racks_per_week"]["values"], scenario), "scenario", "J4")
    add("vr_peak_ratio_to_gb300", pick(d["vr_trend"]["peak_ratio_to_gb300"], scenario), "scenario", "J3")
    add("forecast_sd_gb300", pick(d["forecast_cumulative_revision_sd"]["gb300"], scenario), "scenario", "J5")
    add("forecast_sd_vr", pick(d["forecast_cumulative_revision_sd"]["vr"], scenario), "scenario", "J5")
    add("first_pass_yield_gb300", pick(o["first_pass_yield"]["gb300"], scenario), "scenario", "J6")
    add("first_pass_yield_vr", pick(o["first_pass_yield"]["vr"], scenario), "scenario", "J6")
    add("capacity_multiplier", pick(o["weekly_capacity_multiplier"]["values"], scenario), "scenario", "L3")
    add("bonepile_repair_weeks", pick(o["bonepile_repair_weeks"]["values"], scenario), "scenario", "L3")
    add("repair_success_rate", pick(o["repair_success_rate"]["values"], scenario), "scenario", "L3")
    add("supplier_on_time_rate", pick(s["supplier_on_time_rate"]["values"], scenario), "scenario", "J8")
    add("nvidia_allocation_rate", pick(s["nvidia_allocation_rate"]["values"], scenario), "scenario", "J9")
    add("no_evidence_lead_time_weeks", pick(s["no_evidence_lead_time_weeks"]["values"], scenario), "scenario", "J7")
    add("safety_stock_weeks", pick(pl["safety_stock_weeks"]["values"], scenario), "decision", "J12")
    add("eco_count", pick(cfg["eco"]["count"], scenario), "scenario", "L3")
    add("lot_sizing", pl["lot_sizing"]["value"], "method", "L5")
    pd.DataFrame(params).to_csv(outdir / "scenario_parameter.csv", index=False)

    # answer key for injected issues (NOT loaded into the warehouse)
    key = dict(out["issues"])
    key["po_mixed_date_format_rows"] = int(len(idx_fmt))
    key["po_missing_supplier_rows"] = int(len(idx_sup))
    key["receipt_duplicate_rows"] = int(len(raw_rc) - len(rc))
    (ROOT / "tests").mkdir(exist_ok=True)
    (ROOT / "tests" / f"injected_issues_answer_key_{scenario}.json").write_text(json.dumps(key, indent=2, default=int))
    return key


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", default=None, choices=["low", "mid", "high"])
    ap.add_argument("--out", default=str(ROOT / "data" / "raw"))
    a = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config" / "parameters.yaml").read_text())
    scenario = a.scenario or cfg["active_scenario"]
    sim, out = run(cfg, scenario)
    key = export(cfg, sim, out, Path(a.out), scenario)
    print(f"scenario={scenario}: {len(out['pos'])} POs, {len(out['receipts'])} receipts, "
          f"{len(out['racks'])} racks built, {len(out['ships'])} shipped, {len(out['bonepile'])} into bonepile")
    print("injected issues:", {k: (len(v) if isinstance(v, list) else v) for k, v in key.items()})


if __name__ == "__main__":
    main()
