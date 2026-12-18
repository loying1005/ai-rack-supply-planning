"""
One-at-a-time (OAT) sensitivity analysis on the simulation.

Base case = every parameter at 'mid'. Each parameter is then moved to its 'low' and its 'high' value while
every other parameter stays at 'mid'. Each setting is run with the same N random seeds (common random
numbers), so the difference to the base case on the same seed isolates the parameter's effect from noise.

KPIs (analysis window weeks 1-26, per product and both products together) use the same definitions as
the SQL queries, and tests/validate_sensitivity.py checks that they match the SQL results on the base case:
  otd_pct               on-time delivery, FIFO, racks due in the window          (Q8)
  ctb_attainment_pct    sum min(CTB, build target) / sum build target             (Q8)
  gated_weeks           product-weeks where material CTB < build target, i.e. Q1 names a gating part (Q1)
  backlog_end_pct       open backlog at week 26 / racks due in weeks 1-26         (Q8)
  hpm_inventory_usd_m   average on-hand value of host processor boards, USD m     (only parts with a public cost, E1-E3)
  eo_units              excess + obsolete units at week 26                         (Q5)

Usage:  python src/sensitivity.py [--seeds 30] [--out tableau/data]
Writes  sensitivity_runs.csv (one row per parameter x level x seed x product)
        sensitivity_summary.csv (one row per parameter x level x product x KPI; feeds the Tableau tornado)
        safety_stock_curve.csv (safety stock 0-6 weeks, everything else mid: service vs inventory trade-off)
"""
from __future__ import annotations

import argparse
import copy
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

import generate_data as g

ROOT = Path(__file__).resolve().parents[1]
WINDOW = range(1, 27)
COVERAGE_WEEKS = 13          # Q5 / parameters.yaml eo.coverage_weeks

# name, label, type, evidence ref, key paths inside parameters.yaml that hold {low, mid, high}
PARAMS = [
    ("gb300_volume", "GB300 volume (racks/week)", "scenario", "J4",
     [("demand", "gb300_racks_per_week", "values")]),
    ("vr_peak_ratio", "VR peak volume vs GB300", "scenario", "J3",
     [("demand", "vr_trend", "peak_ratio_to_gb300")]),
    ("forecast_volatility", "Forecast revision SD (GB300 / VR)", "scenario", "J5",
     [("demand", "forecast_cumulative_revision_sd", "gb300"), ("demand", "forecast_cumulative_revision_sd", "vr")]),
    ("first_pass_yield", "First-pass test yield (GB300 / VR)", "scenario", "J6",
     [("operations", "first_pass_yield", "gb300"), ("operations", "first_pass_yield", "vr")]),
    ("capacity", "Line capacity multiplier", "scenario", "L3",
     [("operations", "weekly_capacity_multiplier", "values")]),
    ("repair_weeks", "Bonepile repair time (weeks)", "scenario", "L3",
     [("operations", "bonepile_repair_weeks", "values")]),
    ("repair_success", "Bonepile repair success rate", "scenario", "L3",
     [("operations", "repair_success_rate", "values")]),
    ("supplier_otd", "Supplier on-time rate", "scenario", "J8",
     [("supply", "supplier_on_time_rate", "values")]),
    ("nvidia_allocation", "NVIDIA allocation fill rate", "scenario", "J9",
     [("supply", "nvidia_allocation_rate", "values")]),
    ("lead_time_no_evidence", "Lead time, parts without evidence (weeks)", "scenario", "J7",
     [("supply", "no_evidence_lead_time_weeks", "values")]),
    ("lead_time_evidence", "Lead time, CDU / manifold / cold plate", "evidence_range", "F2-F4",
     "lead_time_level"),
    ("safety_stock", "Safety stock (weeks)", "decision", "J12",
     [("planning", "safety_stock_weeks", "values")]),
    ("eco_count", "Engineering changes (ECOs)", "scenario", "L3",
     [("eco", "count")]),
]

KPIS = {
    "otd_pct": ("On-time delivery %", "higher"),
    "ctb_attainment_pct": ("CTB attainment %", "higher"),
    "gated_weeks": ("Material-gated weeks", "lower"),
    "backlog_end_pct": ("Backlog at wk 26, % of demand", "lower"),
    "hpm_inventory_usd_m": ("Avg HPM inventory, USD m", "lower"),
    "eo_units": ("E&O units at wk 26", "lower"),
}


def get_in(d, path):
    for k in path:
        d = d[k]
    return d


def value_label(cfg, spec, level):
    if spec == "lead_time_level":
        parts = pd.read_csv(ROOT / "config" / "parts.csv").drop_duplicates("part_id")
        ev = parts[parts.lead_time_basis.str.startswith("F")]
        col = f"lead_time_{level}"
        return " / ".join(f"{k} {int(v)}" for k, v in ev.groupby(ev.part_id.str.split("-").str[1])[col].first().items())
    vals = [get_in(cfg, p)[level] for p in spec]
    return " / ".join(f"{v:g}" for v in vals)


def setting(cfg, spec, level, seed):
    """Return (cfg, lead_time_level) with one parameter moved to `level`, everything else at mid."""
    c = copy.deepcopy(cfg)
    c["random_seed"] = seed
    if spec is None:
        return c, None
    if spec == "lead_time_level":
        return c, level
    for p in spec:
        d = get_in(c, p)
        d["mid"] = d[level]
    return c, None


# ---------------------------------------------------------------- KPIs from one simulation run
def kpis(sim, out) -> dict[str, dict[str, float]]:
    cfg, fc, first = sim.cfg, out["fc"], out["first"]
    weeks = out["weeks"]
    ss_wk = g.pick(cfg["planning"]["safety_stock_weeks"]["values"], "mid")
    prods = g.PRODUCTS
    res = {p: {} for p in prods + ["All"]}

    # OTD (FIFO) and backlog, as in Q8
    ship_by = defaultdict(int)
    for s in out["ships"]:
        ship_by[(s["product_id"], s["ship_week"])] += 1
    agg = defaultdict(float)
    for p in prods:
        cum_due = cum_ship = 0
        for w in weeks:
            due = fc[(p, w, w)]
            cum_due += due
            cum_ship += ship_by[(p, w)]
            if w in WINDOW:
                on_time = min(due, max(cum_ship - (cum_due - due), 0))
                agg[(p, "due")] += due
                agg[(p, "on_time")] += on_time
        agg[(p, "backlog_end")] = cum_due - cum_ship

    # CTB attainment and material-gated weeks, as in Q8 / Q1
    for r in out["prod_rows"]:
        if r["week_no"] in WINDOW:
            p = r["product_id"]
            agg[(p, "target")] += r["build_target"]
            agg[(p, "ctb_capped")] += min(r["ctb_racks"], r["build_target"])
            agg[(p, "gated")] += r["ctb_racks"] < r["build_target"]

    # inventory: HPM value (the only parts with a public unit cost)
    scope = {pid: pt.scope for pid, pt in sim.parts.items()}
    for row in out["inv"]:
        pt = sim.parts[row["part_id"]]
        if row["week_no"] in WINDOW and pt.unit_cost:
            agg[(pt.scope, "hpm_usd")] += row["qty_on_hand"] * pt.unit_cost / len(WINDOW)

    # E&O at week 26, as in Q5
    asof = max(WINDOW)
    onhand = {r["part_id"]: r["qty_on_hand"] for r in out["inv"] if r["week_no"] == asof}
    for pid, oh in onhand.items():
        if oh <= 0:
            continue
        pt = sim.parts[pid]
        need = sum(g.qty(sim, p, pid, t) * fc[(p, asof, t)]
                   for p in prods for t in range(asof + 1, asof + COVERAGE_WEEKS + 1))
        obsolete = pt.active_to is not None and pt.active_to <= asof + 1
        eo = oh if obsolete else max(oh - round(need * (1 + ss_wk / COVERAGE_WEEKS)), 0)
        for key in {scope[pid], "All"}:
            agg[(key, "eo_units")] += eo

    def ratio(a, b):
        return 100.0 * a / b if b else float("nan")

    for p in prods + ["All"]:
        src = prods if p == "All" else [p]
        s = lambda k: sum(agg[(q, k)] for q in src)
        res[p]["otd_pct"] = ratio(s("on_time"), s("due"))
        res[p]["ctb_attainment_pct"] = ratio(s("ctb_capped"), s("target"))
        res[p]["gated_weeks"] = s("gated")
        res[p]["backlog_end_pct"] = ratio(s("backlog_end"), s("due"))
        res[p]["hpm_inventory_usd_m"] = s("hpm_usd") / 1e6
        res[p]["eo_units"] = agg[(p, "eo_units")]
    return res


# ---------------------------------------------------------------- driver
def run_all(cfg, seeds):
    rows = []
    settings = [("base", "Base case (all mid)", "base", "", None, "mid")]
    for name, label, typ, ref, spec in PARAMS:
        for level in ("low", "high"):
            settings.append((name, label, typ, ref, spec, level))
    for name, label, typ, ref, spec, level in settings:
        vlabel = "all mid" if spec is None else value_label(cfg, spec, level)
        for seed in seeds:
            c, lt_level = setting(cfg, spec, level, seed)
            sim, out = g.run(c, "mid", lead_time_level=lt_level)
            for prod, k in kpis(sim, out).items():
                rows.append(dict(param=name, param_label=label, param_type=typ, evidence_ref=ref, level=level,
                                 value_label=vlabel, seed=seed, product=prod, **k))
    return pd.DataFrame(rows)


def summarise(runs: pd.DataFrame) -> pd.DataFrame:
    long = runs.melt(id_vars=["param", "param_label", "param_type", "evidence_ref", "level", "value_label",
                              "seed", "product"], value_vars=list(KPIS), var_name="kpi", value_name="value")
    base = long[long.param == "base"][["seed", "product", "kpi", "value"]].rename(columns={"value": "base_value"})
    long = long.merge(base, on=["seed", "product", "kpi"])
    long["delta"] = long.value - long.base_value
    grp = long.groupby(["param", "param_label", "param_type", "evidence_ref", "level", "value_label", "product", "kpi"],
                       sort=False)
    s = grp.agg(n_seeds=("seed", "nunique"), mean=("value", "mean"),
                p10=("value", lambda x: x.quantile(0.1)), p90=("value", lambda x: x.quantile(0.9)),
                base_mean=("base_value", "mean"), delta_vs_base=("delta", "mean"),
                delta_sd=("delta", "std")).reset_index()
    s["delta_se"] = s.delta_sd / np.sqrt(s.n_seeds)
    # paired difference beyond 2 standard errors = effect is not seed noise
    s["beyond_noise"] = (s.delta_vs_base.abs() > 2 * s.delta_se) & (s.delta_vs_base.abs() > 1e-9)
    s["kpi_label"] = s.kpi.map(lambda k: KPIS[k][0])
    s["better_when"] = s.kpi.map(lambda k: KPIS[k][1])
    sign = np.where(s.better_when == "higher", 1, -1)
    s["effect"] = np.where(~s.beyond_noise, "within noise", np.where(sign * s.delta_vs_base > 0, "better", "worse"))
    # tornado order: swing = |high - low| per parameter x product x KPI
    piv = s[s.param != "base"].pivot_table(index=["param", "product", "kpi"], columns="level",
                                           values="delta_vs_base").reset_index()
    piv["swing"] = (piv["high"] - piv["low"]).abs()
    piv["swing_rank"] = piv.groupby(["product", "kpi"]).swing.rank(ascending=False, method="first").astype(int)
    s = s.merge(piv[["param", "product", "kpi", "swing", "swing_rank"]], on=["param", "product", "kpi"], how="left")
    s = s.drop(columns="delta_sd")
    num = ["mean", "p10", "p90", "base_mean", "delta_vs_base", "delta_se", "swing"]
    s[num] = s[num].round(3)
    return s


def safety_stock_curve(cfg, seeds, weeks=range(0, 7)):
    """Safety stock is the planner's own lever (a decision, not an uncertainty): trace service vs inventory."""
    rows = []
    for ss in weeks:
        for seed in seeds:
            c, _ = setting(cfg, None, "mid", seed)
            c["planning"]["safety_stock_weeks"]["values"]["mid"] = ss
            sim, out = g.run(c, "mid")
            for prod, k in kpis(sim, out).items():
                rows.append(dict(safety_stock_weeks=ss, seed=seed, product=prod, **k))
    df = pd.DataFrame(rows)
    q = lambda p: (lambda x: x.quantile(p))
    agg = {f"{k}_{stat}": (k, fn) for k in KPIS for stat, fn in
           [("mean", "mean"), ("p10", q(0.1)), ("p90", q(0.9))]}
    return df.groupby(["safety_stock_weeks", "product"]).agg(**agg).reset_index().round(3)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=30)
    ap.add_argument("--out", default=str(ROOT / "tableau" / "data"))
    a = ap.parse_args()
    cfg = yaml.safe_load((ROOT / "config" / "parameters.yaml").read_text())
    seeds = [cfg["random_seed"] + i for i in range(a.seeds)]
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    runs = run_all(cfg, seeds)
    summ = summarise(runs)
    runs.round(3).to_csv(out / "sensitivity_runs.csv", index=False)
    summ.to_csv(out / "sensitivity_summary.csv", index=False)
    curve = safety_stock_curve(cfg, seeds)
    curve.to_csv(out / "safety_stock_curve.csv", index=False)
    print(f"{runs.param.nunique() - 1} parameters x 2 levels + base, {len(seeds)} seeds -> {len(runs)} rows")

    # console tornado for the headline KPIs, both products
    for kpi in KPIS:
        t = summ[(summ["product"] == "All") & (summ.kpi == kpi) & (summ.param != "base")]
        t = t.pivot_table(index=["param_label", "swing"], columns="level", values="delta_vs_base").reset_index()
        t = t.sort_values("swing", ascending=False).head(5)
        base = summ[(summ["product"] == "All") & (summ.kpi == kpi) & (summ.param == "base")]["mean"].iloc[0]
        print(f"\n{KPIS[kpi][0]} (base {base:.2f}) - top 5 by swing")
        for r in t.itertuples(index=False):
            print(f"  {r.param_label:45s} low {r.low:+8.2f}   high {r.high:+8.2f}")

    print("\nSafety stock curve (both products, mean of seeds)")
    c = curve[curve["product"] == "All"]
    for r in c.itertuples(index=False):
        print(f"  SS {r.safety_stock_weeks} wk: OTD {r.otd_pct_mean:5.1f}%  CTB {r.ctb_attainment_pct_mean:5.1f}%  "
              f"HPM inventory ${r.hpm_inventory_usd_m_mean:6.1f}m  E&O {r.eo_units_mean:6.1f} units")


if __name__ == "__main__":
    main()
