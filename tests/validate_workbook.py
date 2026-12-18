"""
Validate excel/AI_Rack_Material_Planning.xlsx.

  1. Structure: banner on every sheet, report numbers are formulas, Excel 365 functions are stored with their
     _xlfn prefix, no implicit-intersection '@', dynamic arrays carry cm="1" + xl/metadata.xml.
  2. Recalculate with LibreOffice (headless, >= 24.8 for XLOOKUP / FILTER / SORTBY) and scan every sheet for
     #REF!, #N/A, #VALUE!, #NAME?, #DIV/0!, #NUM!, #NULL!.
  3. Spot-check formula results against the SQL queries run directly on the database, including different
     drop-down selections (inputs are changed in a copy and recalculated again).

Usage:  python tests/validate_workbook.py [--dsn ...] [--soffice soffice] [--xlsx excel/AI_Rack_Material_Planning.xlsx]
        DSN defaults to $PG_DSN, soffice to $SOFFICE or 'soffice'.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import pandas as pd
import psycopg2
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from export_for_excel import QDIR, ctb_parts_sql, run, statements  # noqa: E402

ERRORS = {"#REF!", "#N/A", "#VALUE!", "#NAME?", "#DIV/0!", "#NUM!", "#NULL!", "Err:502", "Err:504", "Err:508"}
BANNER = "Simulated data — see docs/assumptions.md"
REPORTS = ["CTB_Report", "Forecast_Waterfall", "Shortage_Recovery", "EO_Analysis", "Inventory_Health",
           "Supplier_Scorecard", "Weekly_KPI"]
NEW_FUNCS = ["XLOOKUP", "FILTER", "SORTBY", "SEQUENCE", "MINIFS", "MAXIFS", "UNIQUE", "LET", "TAKE", "XMATCH"]
# typed numbers allowed on report sheets: drop-down / input cells, and one constant documented as taken from Q5
ALLOWED_CONSTANTS = {("Inventory_Health", "B6")}

results: list[tuple[bool, str]] = []


def check(ok: bool, label: str, detail: str = ""):
    results.append((bool(ok), label))
    print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))


def close(a, b, tol=1e-6):
    try:
        return abs(float(a) - float(b)) <= tol
    except (TypeError, ValueError):
        return a == b


# ----------------------------------------------------------------------------- LibreOffice
def strip_cached(xlsx: Path) -> Path:
    """Copy without cached formula results, so LibreOffice has to calculate every formula itself."""
    tmp = Path(tempfile.mkdtemp()) / xlsx.name
    with zipfile.ZipFile(xlsx) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.startswith("xl/worksheets/sheet"):
                data = re.sub(rb'(<f[^>]*>.*?</f>|<f[^>]*/>)<v>.*?</v>', rb"\1<v></v>", data, flags=re.S)
            zout.writestr(item, data)
    return tmp


def recalc(xlsx: Path, soffice: str) -> Path:
    xlsx = strip_cached(xlsx)
    out = Path(tempfile.mkdtemp())
    subprocess.run([soffice, "--headless", "--calc", "--convert-to", "xlsx", "--outdir", str(out), str(xlsx)],
                   check=True, capture_output=True, timeout=600)
    f = out / xlsx.name
    assert f.exists(), f"LibreOffice produced no output for {xlsx}"
    return f


def with_inputs(xlsx: Path, sheet: str, values: dict) -> Path:
    """Copy of the workbook with input cells changed (edits the sheet XML, so nothing else is touched)."""
    wb = load_workbook(xlsx, read_only=True)
    idx = wb.sheetnames.index(sheet) + 1
    wb.close()
    tmp = Path(tempfile.mkdtemp()) / xlsx.name
    with zipfile.ZipFile(xlsx) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == f"xl/worksheets/sheet{idx}.xml":
                for ref, v in values.items():
                    pat = re.compile(rb'<c r="' + ref.encode() + rb'"( s="\d+")?[^>]*>.*?</c>', re.S)
                    m = pat.search(data)
                    assert m, f"{sheet}!{ref} not found"
                    s = m.group(1) or b""
                    new = (b'<c r="' + ref.encode() + b'"' + s + b' t="n"><v>' + str(v).encode() + b"</v></c>"
                           if isinstance(v, (int, float)) else
                           b'<c r="' + ref.encode() + b'"' + s + b' t="inlineStr"><is><t>' + str(v).encode() + b"</t></is></c>")
                    data = data[:m.start()] + new + data[m.end():]
            zout.writestr(item, data)
    return tmp


# ----------------------------------------------------------------------------- checks
def structure_checks(xlsx: Path):
    wb = load_workbook(xlsx)                                   # formulas, not values
    missing = [ws.title for ws in wb if ws["A1"].value != BANNER]
    check(not missing, "Every sheet has the 'Simulated data' banner in A1", f"missing: {missing}" if missing else f"{len(wb.sheetnames)} sheets")

    hard, bad_prefix, at_sign = [], [], []
    for name in REPORTS:
        ws = wb[name]
        spill = set()                                          # cached results of dynamic arrays are not typed numbers
        for row in ws.iter_rows():
            for c in row:
                if hasattr(c.value, "ref"):
                    for rr in ws[c.value.ref]:
                        spill.update(x.coordinate for x in rr)
        for row in ws.iter_rows():
            for c in row:
                v = c.value
                text = v.text if hasattr(v, "text") else v
                if isinstance(text, str) and text.startswith("="):
                    for fn in NEW_FUNCS:
                        if re.search(rf"(?<![\w.]){fn}\(", text):
                            bad_prefix.append(f"{name}!{c.coordinate}")
                    if re.search(r"(?<![\"\w])@", text):
                        at_sign.append(f"{name}!{c.coordinate}")
                elif isinstance(v, (int, float)) and not isinstance(v, bool) and c.coordinate not in spill:
                    is_input = c.fill is not None and c.fill.fgColor is not None and c.fill.fgColor.rgb in ("00FFF2CC", "FFFFF2CC")
                    if not is_input and (name, c.coordinate) not in ALLOWED_CONSTANTS:
                        hard.append(f"{name}!{c.coordinate}={v}")
    check(not hard, "Report sheets contain no typed-in numbers (only formulas or yellow input cells)", ", ".join(hard[:10]))
    check(not bad_prefix, "Excel 365 functions are stored with the _xlfn prefix (no #NAME? in Excel)", ", ".join(bad_prefix[:10]))
    check(not at_sign, "No implicit-intersection '@' in any formula", ", ".join(at_sign[:10]))

    with zipfile.ZipFile(xlsx) as z:
        names = z.namelist()
        sheets = [n for n in names if n.startswith("xl/worksheets/sheet")]
        arrays = sum(len(re.findall(rb'<f t="array"', z.read(n))) for n in sheets)
        dyn = sum(len(re.findall(rb'cm="1"[^>]*><f t="array"', z.read(n))) for n in sheets)
        meta = "xl/metadata.xml" in names and b"dynamicArrayProperties" in z.read("xl/metadata.xml")
    check(arrays > 0 and arrays == dyn and meta, "Dynamic-array formulas are flagged for Excel 365 (cm=1 + metadata.xml)",
          f"{dyn}/{arrays} array formulas")


def error_scan(calc_wb):
    found = []
    for ws in calc_wb:
        for row in ws.iter_rows():
            for c in row:
                if isinstance(c.value, str) and c.value.strip() in ERRORS:
                    found.append(f"{ws.title}!{c.coordinate}={c.value}")
    check(not found, "No #REF!/#N/A/#VALUE!/#NAME?/#DIV/0! after recalculation", f"{len(found)} errors: {found[:8]}" if found else "all sheets")


def sql_frames(cur):
    q = lambda f, i=0: run(cur, statements(QDIR / f)[i])
    q2 = statements(QDIR / "02_shortage_list.sql")[0]
    return dict(
        q1=q("01_ctb_weekly.sql"), parts=run(cur, ctb_parts_sql()),
        q2=lambda wk: run(cur, q2.replace("20 AS asof_week", f"{wk} AS asof_week")),
        q3a=q("03_forecast_waterfall.sql", 0), q3b=q("03_forecast_waterfall.sql", 1), q3c=q("03_forecast_waterfall.sql", 2),
        q4=q("04_supplier_otd.sql"), q5=q("05_excess_obsolete.sql"), q8=q("08_kpi_weekly.sql"),
        past_due=lambda wk: run(cur, f"""
            SELECT po.part_id, COUNT(*) AS n
            FROM purchase_order po
            LEFT JOIN (SELECT po_id, SUM(qty_received) q FROM receipt WHERE receipt_week <= {wk} GROUP BY 1) r USING (po_id)
            WHERE po.order_week <= {wk} AND po.promised_week <= {wk} AND COALESCE(r.q, 0) < po.qty_ordered
            GROUP BY 1"""),
    )


def ctb_checks(xlsx, soffice, S, combos):
    for week, prod in combos:
        ws = load_workbook(recalc(with_inputs(xlsx, "CTB_Report", {"B5": week, "B6": prod}), soffice), data_only=True)["CTB_Report"]
        r = S["q1"][(S["q1"].week_no == week) & (S["q1"].product_id == prod)].iloc[0]
        parts = S["parts"][(S["parts"].week_no == week) & (S["parts"].product_id == prod)].copy()
        parts["rs"] = parts.available // parts.qty_per_rack
        top = parts.sort_values(["rs", "part_id"]).head(5)
        att = None if r.demand_to_build == 0 else min(r.ctb_racks, r.demand_to_build) / r.demand_to_build
        gating = r.gating_part if isinstance(r.gating_part, str) else "None — clear to build"
        ok = (ws["B10"].value == r.demand_to_build and ws["B11"].value == r.ctb_racks and ws["B12"].value == r.ctb_racks
              and ws["B13"].value == r.racks_built and ws["B14"].value == r.material_short_racks and ws["B15"].value == gating
              and (close(ws["B17"].value, att) if att is not None else str(ws["B17"].value).startswith("n/a"))
              and [ws[f"A{i}"].value for i in range(22, 27)] == list(top.part_id)
              and [ws[f"D{i}"].value for i in range(22, 27)] == [int(x) for x in top.rs])
        check(ok, f"CTB_Report week {week} {prod}: demand/CTB/built/short/gating/attainment + top-5 = SQL Q1",
              f"CTB {ws['B11'].value} vs {r.ctb_racks}, gating {ws['B15'].value} vs {gating}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsn", default=os.environ.get("PG_DSN", "host=/tmp user=postgres dbname=rack_scm"))
    ap.add_argument("--soffice", default=os.environ.get("SOFFICE", "soffice"))
    ap.add_argument("--xlsx", default=str(ROOT / "excel" / "AI_Rack_Material_Planning.xlsx"))
    a = ap.parse_args()
    xlsx = Path(a.xlsx)
    if not shutil.which(a.soffice) and not Path(a.soffice).exists():
        sys.exit(f"LibreOffice not found: {a.soffice}")

    structure_checks(xlsx)
    calc_path = recalc(xlsx, a.soffice)
    calc = load_workbook(calc_path, data_only=True)
    error_scan(calc)

    with psycopg2.connect(a.dsn) as conn, conn.cursor() as cur:
        cur.execute("SET search_path TO scm")
        S = sql_frames(cur)

        # 1. CTB report at several drop-down selections
        ctb_checks(xlsx, a.soffice, S, [(20, "VR"), (5, "GB300"), (6, "GB300"), (26, "VR"), (1, "VR")])

        # 2. Forecast waterfall (default product + GB300)
        for prod in ("VR", "GB300"):
            wb = calc if prod == calc["Forecast_Waterfall"]["B5"].value else \
                load_workbook(recalc(with_inputs(xlsx, "Forecast_Waterfall", {"B5": prod}), a.soffice), data_only=True)
            ws = wb["Forecast_Waterfall"]
            tg = {ws.cell(8, j).value: j for j in range(2, 15)}
            vr = {ws.cell(i, 1).value: i for i in range(9, 35)}
            f = S["q3a"][S["q3a"].product_id == prod]
            bad = [(v, t) for v, t, q in f[["version_week", "target_week", "qty_racks"]].itertuples(index=False)
                   if ws.cell(vr[v], tg[t]).value != q]
            check(not bad and len(f) > 0, f"Forecast_Waterfall {prod}: all {len(f)} matrix cells = SQL Q3a", f"mismatches {bad[:5]}")
            hdr = next(i for i in range(30, 60) if ws.cell(i, 1).value == "Target week")
            b = S["q3b"][(S["q3b"].product_id == prod) & S["q3b"].target_week.between(14, 26)]
            bad = [t for t, ff, fo in b[["target_week", "first_forecast", "firm_order"]].itertuples(index=False)
                   if ws.cell(hdr + t - 13, 2).value != ff or ws.cell(hdr + t - 13, 3).value != fo]
            check(not bad, f"Forecast_Waterfall {prod}: first forecast vs final order = SQL Q3b", f"bad target weeks {bad}")
        ws = calc["Forecast_Waterfall"]
        hdr = next(i for i in range(40, 90) if ws.cell(i, 1).value == "Weeks out")
        bad = []
        for prod, col in (("GB300", 2), ("VR", 3)):
            for wo, mape in S["q3c"][S["q3c"].product_id == prod][["weeks_out", "mape_pct"]].itertuples(index=False):
                if not close(ws.cell(hdr + 1 + wo, col).value, float(mape) / 100):
                    bad.append((prod, wo))
        check(not bad, "Forecast_Waterfall: MAPE by weeks out = SQL Q3c (both products)", f"mismatches {bad[:5]}")

        # 3. Shortage list + past-due PO line count (default base week and two others)
        for wk in (calc["Shortage_Recovery"]["B5"].value, 18, 14):
            wb = calc if wk == calc["Shortage_Recovery"]["B5"].value else \
                load_workbook(recalc(with_inputs(xlsx, "Shortage_Recovery", {"B5": wk}), a.soffice), data_only=True)
            ws = wb["Shortage_Recovery"]
            q2, pdue = S["q2"](wk), S["past_due"](wk).set_index("part_id").n
            n = len(q2)
            got = [(ws[f"A{9 + i}"].value, ws[f"E{9 + i}"].value, ws[f"F{9 + i}"].value, ws[f"G{9 + i}"].value, ws[f"J{9 + i}"].value)
                   for i in range(n)]
            exp = [(p, fs, ms, pq, int(pdue.get(p, 0))) for p, fs, ms, pq in
                   q2[["part_id", "first_short_week", "max_shortage_qty", "past_due_po_qty"]].itertuples(index=False)]
            check(got == exp, f"Shortage_Recovery base week {wk}: {n} short parts, qty and past-due PO lines = SQL Q2",
                  f"got {got} expected {exp}" if got != exp else "")

        # 4. E&O and inventory health
        ws = calc["EO_Analysis"]
        q5 = S["q5"]
        obs = q5[q5.eo_class == "obsolete (ECO)"]
        check(ws["B8"].value == len(obs) and ws["C8"].value == obs.eo_units.sum() and ws["B11"].value == len(q5)
              and ws["A16"].value == q5.part_id.iloc[0] and ws["H16"].value == q5.eo_units.iloc[0],
              "EO_Analysis: obsolete parts / units / total parts = SQL Q5", f"obsolete units {ws['C8'].value} vs {obs.eo_units.sum()}")
        ws = calc["Inventory_Health"]
        bad = []
        for i, (p, woc) in enumerate(q5[["part_id", "weeks_of_cover"]].itertuples(index=False)):
            v = ws[f"I{13 + i}"].value
            if ws[f"A{13 + i}"].value != p or (pd.isna(woc) and v != "no demand") or (not pd.isna(woc) and round(v + 1e-9, 1) != float(woc)):
                bad.append(p)
        check(not bad, "Inventory_Health: weeks of cover (formula) = SQL Q5 weeks_of_cover for every part", f"mismatches {bad}")
        below = sum(1 for i in range(len(q5)) if ws[f"J{13 + i}"].value == "Below safety stock")
        exp_below = int(((q5.qty_on_hand < q5.need_next_13w / 13 * 2) & (q5.need_next_13w > 0)).sum())
        check(below == exp_below, "Inventory_Health: parts below safety stock = SQL count", f"{below} vs {exp_below}")

        # 5. Supplier scorecard (formula table and pivot table) vs Q4
        ws = calc["Supplier_Scorecard"]
        q4 = S["q4"].set_index("supplier_id")
        bad = []
        for r in range(6, 6 + len(q4)):
            sid = ws[f"A{r}"].value
            s = q4.loc[sid]
            if not (ws[f"D{r}"].value == s.po_lines and round(ws[f"F{r}"].value * 100, 1) == float(s.otd_line_pct)
                    and round(ws[f"I{r}"].value * 100, 1) == float(s.otd_qty_pct)
                    and round(ws[f"K{r}"].value, 2) == float(s.avg_weeks_late_when_late)):
                bad.append(sid)
        check(not bad, "Supplier_Scorecard: PO lines, OTD by line, OTD by qty, weeks late = SQL Q4 (all suppliers)", f"mismatches {bad}")
        piv = {ws[f"A{r}"].value: (ws[f"B{r}"].value, ws[f"C{r}"].value) for r in range(20, 60)
               if isinstance(ws[f"A{r}"].value, str) and ws[f"A{r}"].value.startswith("SUP-") and isinstance(ws[f"B{r}"].value, (int, float))
               and r > 6 + len(q4) + 5}
        check(piv and all(piv[s][0] == q4.loc[s].po_lines for s in q4.index), "Supplier_Scorecard: pivot table PO lines = SQL Q4",
              f"{len(piv)} suppliers in pivot")

        # 6. Weekly KPI vs Q8
        ws = calc["Weekly_KPI"]
        q8 = S["q8"]
        bad = []
        for prod, off in (("GB300", 3), ("VR", 7)):
            for row in q8[q8.product_id == prod].itertuples(index=False):
                r = 6 + row.week_no
                for k, fld in enumerate(("otd_pct", "backlog_racks", "ctb_attainment_pct", "first_pass_yield_pct")):
                    exp = getattr(row, fld)
                    got = ws.cell(r, off + k).value
                    if pd.isna(exp):
                        ok = got in (None, "")
                    else:
                        ok = close(got, float(exp) / (1 if fld == "backlog_racks" else 100))
                    if not ok:
                        bad.append((prod, row.week_no, fld))
        check(not bad, "Weekly_KPI: OTD, backlog, CTB attainment, FPY for 26 weeks x 2 products = SQL Q8", f"mismatches {bad[:5]}")

    n_ok = sum(ok for ok, _ in results)
    print(f"\n{n_ok}/{len(results)} checks passed")
    sys.exit(0 if n_ok == len(results) else 1)


if __name__ == "__main__":
    main()
