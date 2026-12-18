"""
Build excel/AI_Rack_Material_Planning.xlsx from the CSV extracts in excel/data/ (src/export_for_excel.py).

Design rules
  * Data_* sheets hold the query results as imported values (plus a few helper formula columns).
  * Every number on a report sheet is an Excel formula over the Data_* sheets. Nothing is typed in.
  * Dynamic-array formulas (FILTER, SORTBY, SEQUENCE) are written as Excel 365 dynamic arrays
    (cell metadata cm="1" + xl/metadata.xml), so Excel opens them without '@' or {} braces.
  * Light-yellow cells are the only cells a planner is meant to edit.

Usage:  python src/build_workbook.py [--data excel/data] [--out excel/AI_Rack_Material_Planning.xlsx]
"""
from __future__ import annotations

import argparse
import datetime
import os
import subprocess
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference, Series
from openpyxl.formatting.rule import ColorScaleRule, FormulaRule
from openpyxl.pivot.cache import CacheDefinition, CacheField, CacheSource, SharedItems, WorksheetSource
from openpyxl.pivot.fields import Text
from openpyxl.pivot.table import (DataField, FieldItem, Location, PivotField, PivotTableStyle, RowColField,
                                  RowColItem, TableDefinition)
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L
from openpyxl.workbook.defined_name import DefinedName
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.formula import ArrayFormula
from openpyxl.worksheet.table import Table, TableStyleInfo

ROOT = Path(__file__).resolve().parents[1]

BANNER = "Simulated data — see docs/assumptions.md"
NOTE_EO = "Lot-for-lot ordering (no MOQ data) — E&O is understated"

# ----------------------------------------------------------------------------- styles
GREY_TAB, BLUE_TAB, WHITE_TAB = "808080", "2F5597", "FFFFFF"
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")          # light yellow = editable
HEAD_FILL = PatternFill("solid", fgColor="1F3864")
SUB_FILL = PatternFill("solid", fgColor="D9E1F2")
RED_FILL = PatternFill("solid", fgColor="F8CBAD")
YELLOW_FILL = PatternFill("solid", fgColor="FFE699")
ECO_FILL = PatternFill("solid", fgColor="F4B183")
HEAD_FONT = Font(bold=True, color="FFFFFF")
BANNER_FONT = Font(italic=True, bold=True, color="C00000")
TITLE_FONT = Font(bold=True, size=14, color="1F3864")
SECTION_FONT = Font(bold=True, size=12, color="1F3864")
NOTE_FONT = Font(italic=True, color="595959")
THIN = Side(style="thin", color="BFBFBF")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

FMT_INT, FMT_PCT, FMT_USD, FMT_1DP = "#,##0", "0.0%", "$#,##0", "0.0"

# Excel 365 functions must be stored with their future-function prefix.
PREFIX = {"XLOOKUP": "_xlfn.XLOOKUP", "FILTER": "_xlfn._xlws.FILTER", "SORTBY": "_xlfn.SORTBY",
          "SEQUENCE": "_xlfn.SEQUENCE", "MINIFS": "_xlfn.MINIFS", "MAXIFS": "_xlfn.MAXIFS"}
_FN = re.compile(r"(?<![\w.])(" + "|".join(PREFIX) + r")\(")


def fx(formula: str) -> str:
    return _FN.sub(lambda m: PREFIX[m.group(1)] + "(", formula)


# ----------------------------------------------------------------------------- data sheets
class DataSheet:
    """A Data_* sheet: row 1 banner, row 2 source, row 3 headers, data from row 4."""
    FIRST = 4

    def __init__(self, ws, df: pd.DataFrame):
        self.ws, self.df = ws, df
        self.cols = {c: i + 1 for i, c in enumerate(df.columns)}
        self.last = self.FIRST + max(len(df), 1) - 1

    @property
    def name(self):
        return self.ws.title

    def col(self, c):
        return L(self.cols[c])

    def rng(self, c, a=None, b=None):
        a, b = a or self.FIRST, b or self.last
        return f"{self.name}!${self.col(c)}${a}:${self.col(c)}${b}"

    def block(self, c1, c2):
        return f"{self.name}!${self.col(c1)}${self.FIRST}:${self.col(c2)}${self.last}"

    def rows_where(self, **eq):
        """First/last sheet row of a contiguous block of rows matching eq (used only for chart ranges)."""
        m = pd.Series(True, index=self.df.index)
        for k, v in eq.items():
            m &= self.df[k] == v
        idx = list(self.df.index[m])
        assert idx == list(range(idx[0], idx[-1] + 1)), f"{self.name}: rows for {eq} are not contiguous"
        return self.FIRST + idx[0], self.FIRST + idx[-1]


def to_cell(v):
    if v is None or (isinstance(v, float) and pd.isna(v)) or v is pd.NA:
        return None
    if isinstance(v, str):
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            return datetime.date.fromisoformat(v)
        try:
            f = float(v)
            return int(f) if f.is_integer() and "." not in v else f
        except ValueError:
            return v
    if hasattr(v, "item"):
        v = v.item()
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v


def add_data_sheet(wb, name, df, source, helpers=(), widths=None) -> DataSheet:
    """helpers: list of (header, formula_template using {r} for the row, number_format)."""
    ws = wb.create_sheet(name)
    ws.sheet_properties.tabColor = WHITE_TAB
    ws["A1"] = BANNER
    ws["A1"].font = BANNER_FONT
    ws["A2"] = f"Source: {source} — scenario mid, exported by src/export_for_excel.py (imported values)"
    ws["A2"].font = NOTE_FONT
    for j, c in enumerate(df.columns, 1):
        ws.cell(3, j, c)
    for i, row in enumerate(df.itertuples(index=False), DataSheet.FIRST):
        for j, v in enumerate(row, 1):
            ws.cell(i, j, to_cell(v))
    ds = DataSheet(ws, df)
    n0 = len(df.columns)
    for k, (head, tmpl, fmt) in enumerate(helpers, 1):
        j = n0 + k
        ws.cell(3, j, head)
        ds.cols[head] = j
        for r in range(DataSheet.FIRST, ds.last + 1):
            c = ws.cell(r, j, fx(tmpl.format(r=r)))
            if fmt:
                c.number_format = fmt
    if helpers:
        ws.cell(2, n0 + 1, "Helper columns (formulas) →").font = NOTE_FONT
    ncol = n0 + len(helpers)
    for j in range(1, ncol + 1):
        h = ws.cell(3, j)
        h.font, h.fill = HEAD_FONT, HEAD_FILL
        if j > n0:
            h.fill = PatternFill("solid", fgColor="375623")
        width = max([len(str(h.value))] + [len(str(x)) for x in df.iloc[:200, j - 1]] if j <= n0 else [14])
        ws.column_dimensions[L(j)].width = min(max(width + 2, 9), 48)
        if j <= n0 and pd.api.types.is_numeric_dtype(df.iloc[:, j - 1]):
            for r in range(DataSheet.FIRST, ds.last + 1):
                c = ws.cell(r, j)
                if isinstance(c.value, (int, float)) and abs(c.value) >= 1000:
                    c.number_format = FMT_INT
    ws.freeze_panes = "A4"
    if len(df):
        t = Table(displayName=f"t{name.replace('_', '')}", ref=f"A3:{L(ncol)}{ds.last}")
        t.tableStyleInfo = TableStyleInfo(name="TableStyleLight1", showRowStripes=True)
        ws.add_table(t)
    return ds


# ----------------------------------------------------------------------------- report helpers
def report_sheet(wb, name, title, subtitle):
    ws = wb.create_sheet(name)
    ws.sheet_properties.tabColor = BLUE_TAB
    ws["A1"] = BANNER
    ws["A1"].font = BANNER_FONT
    ws["A2"] = title
    ws["A2"].font = TITLE_FONT
    ws["A3"] = subtitle
    ws["A3"].font = NOTE_FONT
    ws.sheet_view.showGridLines = False
    landscape(ws)
    return ws


def landscape(ws):
    """Print setup: landscape, one page wide."""
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True


def header(ws, row, col, labels, fill=HEAD_FILL, font=HEAD_FONT):
    for j, lab in enumerate(labels):
        c = ws.cell(row, col + j, lab)
        c.fill, c.font, c.border = fill, font, BOX
        c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")


def put(ws, ref, formula, fmt=None, bold=False, box=True):
    c = ws[ref]
    c.value = fx(formula) if isinstance(formula, str) and formula.startswith("=") else formula
    if fmt:
        c.number_format = fmt
    if bold:
        c.font = Font(bold=True)
    if box:
        c.border = BOX
    return c


def dyn(ws, anchor, ref, formula, fmt=None):
    """Excel 365 dynamic-array formula (spills from anchor; ref = expected spill size)."""
    ws[anchor] = ArrayFormula(ref, fx(formula))
    if fmt:
        for row in ws[ref]:
            for c in row:
                c.number_format = fmt


def section(ws, ref, text):
    ws[ref] = text
    ws[ref].font = SECTION_FONT


def note(ws, ref, text):
    ws[ref] = text
    ws[ref].font = NOTE_FONT
    ws[ref].alignment = Alignment(wrap_text=False)


def input_cell(ws, ref, value=None, dv: DataValidation | None = None, fmt=None):
    c = ws[ref]
    if value is not None:
        c.value = value
    c.fill, c.border = INPUT_FILL, BOX
    c.font = Font(bold=True, color="1F3864")
    if fmt:
        c.number_format = fmt
    if dv is not None:
        dv.add(ref)
    return c


def list_dv(ws, formula1, prompt=None):
    dv = DataValidation(type="list", formula1=formula1, allow_blank=True, showDropDown=False)
    dv.error, dv.errorTitle = "Pick a value from the list.", "Invalid entry"
    if prompt:
        dv.prompt, dv.promptTitle = prompt, "Input"
    ws.add_data_validation(dv)
    return dv


def widths(ws, spec: dict):
    for col, w in spec.items():
        ws.column_dimensions[col].width = w


def sql_constant(path: Path, pattern: str) -> int:
    m = re.search(pattern, path.read_text())
    if not m:
        raise ValueError(f"{pattern!r} not found in {path}")
    return int(m.group(1))


# ============================================================================= build
def build(data: Path, out: Path):
    csv = lambda n: pd.read_csv(data / f"{n}.csv")
    q5_path = ROOT / "sql" / "queries" / "05_excess_obsolete.sql"
    eo_asof = sql_constant(q5_path, r"SELECT\s+(\d+)\s+AS asof_week")
    eo_cover = sql_constant(q5_path, r"(\d+)::numeric AS coverage_weeks")

    wb = Workbook()
    cover = wb.active
    cover.title = "Cover"
    report_names = ["CTB_Report", "Forecast_Waterfall", "Shortage_Recovery", "EO_Analysis",
                    "Inventory_Health", "Supplier_Scorecard", "Weekly_KPI"]
    reports = {n: None for n in report_names}          # placeholders keep the tab order: Cover, reports, data
    for n in report_names:
        reports[n] = wb.create_sheet(n)

    # ------------------------------------------------------------------ data sheets
    D = {}
    D["KPI"] = add_data_sheet(wb, "Data_KPI", csv("08_kpi_weekly"), "sql/queries/08_kpi_weekly.sql")
    D["CTB"] = add_data_sheet(wb, "Data_CTB", csv("01_ctb_weekly"), "sql/queries/01_ctb_weekly.sql",
                              helpers=[("key", '=A{r}&"|"&B{r}', None)])
    D["CTBP"] = add_data_sheet(wb, "Data_CTB_Parts", csv("01x_ctb_part_availability"),
                               "sql/queries/01_ctb_weekly.sql, CTE 'avail' (every part, not only the gating one)",
                               helpers=[("racks_supported", "=INT(E{r}/D{r})", FMT_INT)])
    D["FC"] = add_data_sheet(wb, "Data_Forecast", csv("03a_forecast_waterfall"), "sql/queries/03_forecast_waterfall.sql (3a)")
    D["FCS"] = add_data_sheet(wb, "Data_Fcst_Summary", csv("03b_forecast_waterfall"),
                              "sql/queries/03_forecast_waterfall.sql (3b)", helpers=[("key", '=A{r}&"|"&B{r}', None)])
    D["FCE"] = add_data_sheet(wb, "Data_Fcst_Error", csv("03c_forecast_waterfall"),
                              "sql/queries/03_forecast_waterfall.sql (3c)", helpers=[("key", '=A{r}&"|"&B{r}', None)])
    D["SH"] = add_data_sheet(wb, "Data_Shortage", csv("02_shortage_list"),
                             "sql/queries/02_shortage_list.sql, run for as-of weeks 1-26",
                             helpers=[("key", '=A{r}&"|"&B{r}', None)])
    rc = csv("base_receipts")
    D["RC"] = add_data_sheet(wb, "Data_Receipts", rc, "table scm.receipt (after ETL de-duplication)")
    R = D["RC"]
    po_helpers = [
        ("qty_received", f"=SUMIFS({R.rng('qty_received')},{R.rng('po_id')},A{{r}})", FMT_INT),
        ("qty_on_time", f'=SUMIFS({R.rng("qty_received")},{R.rng("po_id")},A{{r}},{R.rng("receipt_week")},"<="&E{{r}})', FMT_INT),
        ("last_receipt_week", f'=IF(I{{r}}=0,"",MAXIFS({R.rng("receipt_week")},{R.rng("po_id")},A{{r}}))', None),
        ("full_receipt_week", '=IF(AND(I{r}>0,I{r}>=F{r}),K{r},"")', None),
        ("otd_in_scope", "=IF(AND(E{r}>=1,E{r}<=26,I{r}>=F{r}),1,0)", None),
        ("otd_line_on_time", "=IF(AND(M{r}=1,J{r}>=F{r}),1,0)", None),
        ("otd_qty_ordered", "=M{r}*F{r}", FMT_INT),
        ("otd_qty_on_time", "=M{r}*J{r}", FMT_INT),
        ("weeks_late", '=IF(AND(M{r}=1,K{r}>E{r}),K{r}-E{r},"")', None),
    ]
    D["PO"] = add_data_sheet(wb, "Data_PO", csv("base_purchase_orders"),
                             "table scm.purchase_order (after ETL fixes); helpers re-derive Q4 / Q2 logic",
                             helpers=po_helpers)
    D["INV"] = add_data_sheet(wb, "Data_Inventory", csv("base_inventory_mes"), "table scm.inventory_mes (physical, all locations)")
    D["EO"] = add_data_sheet(wb, "Data_EO", csv("05_excess_obsolete"), "sql/queries/05_excess_obsolete.sql")
    D["BOM"] = add_data_sheet(wb, "Data_BOM", csv("base_bom"), "table scm.bom joined to scm.dim_part")
    D["PART"] = add_data_sheet(wb, "Data_Parts", csv("base_parts"), "table scm.dim_part")
    D["SUP"] = add_data_sheet(wb, "Data_Suppliers", csv("base_suppliers"), "table scm.dim_supplier")
    D["OTD"] = add_data_sheet(wb, "Data_Supplier_OTD", csv("04_supplier_otd"), "sql/queries/04_supplier_otd.sql")
    D["ECO"] = add_data_sheet(wb, "Data_ECO", csv("base_eco"), "table scm.eco_event")
    D["WK"] = add_data_sheet(wb, "Data_Weeks", csv("base_weeks"), "table scm.dim_week (analysis window)")
    D["PRD"] = add_data_sheet(wb, "Data_Products", csv("base_products"), "table scm.dim_product")
    D["PAR"] = add_data_sheet(wb, "Data_Params", csv("base_parameters"), "table scm.scenario_parameter")

    WK, PRD, PAR, PART = D["WK"], D["PRD"], D["PAR"], D["PART"]
    weeks_list = f"={WK.rng('week_no')}"
    prod_list = f"={PRD.rng('product_id')}"
    param = lambda p: f'VALUE(XLOOKUP("{p}",{PAR.rng("param_name")},{PAR.rng("param_value")}))'

    # named inputs used across sheets
    def name(n, ref):
        wb.defined_names[n] = DefinedName(n, attr_text=ref)

    # ================================================================== CTB_Report
    ws = reports["CTB_Report"]
    wb.remove(ws)
    ws = report_sheet(wb, "CTB_Report", "Weekly Clear-to-Build (CTB) report",
                      "Pick a week and a product. CTB = racks the material on hand + this week's receipts can support "
                      "(min over parts of available ÷ qty per rack).")
    wb.move_sheet(ws, -(len(wb.sheetnames) - 2))
    C, CP = D["CTB"], D["CTBP"]
    put(ws, "A5", "Week", bold=True)
    input_cell(ws, "B5", 20, list_dv(ws, weeks_list, "Analysis week 1-26"))
    put(ws, "A6", "Product", bold=True)
    input_cell(ws, "B6", "VR", list_dv(ws, prod_list, "GB300 or VR"))
    name("CTB_Week", "CTB_Report!$B$5")
    name("CTB_Product", "CTB_Report!$B$6")
    key = 'CTB_Week&"|"&CTB_Product'

    section(ws, "A8", "This week")
    header(ws, 9, 1, ["Metric", "Value", "How it is calculated"])
    cond = f"{C.rng('week_no')},CTB_Week,{C.rng('product_id')},CTB_Product"
    rows = [
        ("Demand to build (racks)", f"=SUMIFS({C.rng('demand_to_build')},{cond})", FMT_INT, "Build target, Q1"),
        ("Clear-to-build (racks)", f"=MINIFS({CP.rng('racks_supported')},{CP.rng('week_no')},CTB_Week,{CP.rng('product_id')},CTB_Product)",
         FMT_INT, "MINIFS over every part's INT(available ÷ qty per rack)"),
        ("CTB per SQL Q1 (check)", f"=SUMIFS({C.rng('ctb_racks')},{cond})", FMT_INT, "Must equal the line above"),
        ("Racks actually built", f"=SUMIFS({C.rng('racks_built')},{cond})", FMT_INT, "Also capped by line capacity"),
        ("Racks short for material", "=MAX(B10-B11,0)", FMT_INT, "Demand − CTB, floored at 0"),
        ("Gating part", f'=IF(B14=0,"None — clear to build",XLOOKUP({key},{C.rng("key")},{C.rng("gating_part")}))', None,
         "Part with the lowest racks-supported (Q1)"),
        ("Parts below demand", f'=COUNTIFS({CP.rng("week_no")},CTB_Week,{CP.rng("product_id")},CTB_Product,{CP.rng("racks_supported")},"<"&B10)',
         FMT_INT, "Parts that cannot cover this week's demand on their own"),
        ("CTB attainment", '=IF(B10=0,"n/a (no demand)",MIN(B11,B10)/B10)', FMT_PCT, "MIN(CTB, demand) ÷ demand"),
    ]
    for i, (lab, f, fmt, how) in enumerate(rows, 10):
        put(ws, f"A{i}", lab, bold=True)
        put(ws, f"B{i}", f, fmt)
        put(ws, f"C{i}", how).font = NOTE_FONT
    ws.conditional_formatting.add("B14", FormulaRule(formula=["B14>0"], fill=RED_FILL))
    ws.conditional_formatting.add("B15", FormulaRule(formula=['B14>0'], fill=RED_FILL))

    section(ws, "A20", "Top 5 constraining parts (lowest racks supported)")
    header(ws, 21, 1, ["Part", "Available (on hand + receipts)", "Qty per rack", "Racks supported", "Description", "Supply type"])
    cw = f"({CP.rng('week_no')}=CTB_Week)*({CP.rng('product_id')}=CTB_Product)"
    blk = CP.block("part_id", "racks_supported")          # part_id, qty_per_rack, available, racks_supported
    dyn(ws, "A22", "A22:D26",
        f"=INDEX(SORTBY(FILTER({blk},{cw}),FILTER({CP.rng('racks_supported')},{cw}),1,FILTER({CP.rng('part_id')},{cw}),1),"
        f"SEQUENCE(5),{{1,3,2,4}})", FMT_INT)
    for r in range(22, 27):
        put(ws, f"E{r}", f'=IF(A{r}="","",XLOOKUP(A{r},{PART.rng("part_id")},{PART.rng("description")}))')
        put(ws, f"F{r}", f'=IF(A{r}="","",XLOOKUP(A{r},{PART.rng("part_id")},{PART.rng("supply_type")}))')
        for col in "ABCD":
            ws[f"{col}{r}"].border = BOX
    ws.conditional_formatting.add("A22:D26", FormulaRule(formula=["$D22<$B$10"], fill=RED_FILL))
    note(ws, "A27", "Red = this part alone cannot cover the week's demand. Formula: INDEX(SORTBY(FILTER(...)), SEQUENCE(5), {1,3,2,4}).")

    section(ws, "H8", "26-week view for the selected product")
    header(ws, 9, 8, ["Week", "Demand", "CTB", "Built", "Short", "Gating part", "CTB attainment"])
    for i in range(26):
        r = 10 + i
        put(ws, f"H{r}", f"=INDEX({WK.rng('week_no')},{i + 1})")
        cnd = f"{C.rng('week_no')},$H{r},{C.rng('product_id')},CTB_Product"
        put(ws, f"I{r}", f"=SUMIFS({C.rng('demand_to_build')},{cnd})", FMT_INT)
        put(ws, f"J{r}", f"=SUMIFS({C.rng('ctb_racks')},{cnd})", FMT_INT)
        put(ws, f"K{r}", f"=SUMIFS({C.rng('racks_built')},{cnd})", FMT_INT)
        put(ws, f"L{r}", f"=SUMIFS({C.rng('material_short_racks')},{cnd})", FMT_INT)
        put(ws, f"M{r}", f'=IF(L{r}=0,"",XLOOKUP($H{r}&"|"&CTB_Product,{C.rng("key")},{C.rng("gating_part")}))')
        put(ws, f"N{r}", f'=IF(I{r}=0,"",MIN(J{r},I{r})/I{r})', FMT_PCT)
    ws.conditional_formatting.add("H10:N35", FormulaRule(formula=["$H10=CTB_Week"], font=Font(bold=True), fill=SUB_FILL))
    ws.conditional_formatting.add("L10:L35", FormulaRule(formula=["$L10>0"], fill=RED_FILL))
    ch = BarChart()
    ch.type, ch.grouping = "col", "clustered"
    ch.title = "Demand vs clear-to-build vs built (selected product)"
    ch.y_axis.title, ch.x_axis.title = "Racks", "Week"
    ch.add_data(Reference(ws, min_col=9, max_col=11, min_row=9, max_row=35), titles_from_data=True)
    ch.set_categories(Reference(ws, min_col=8, min_row=10, max_row=35))
    ch.height, ch.width = 8, 22
    ws.add_chart(ch, "A30")
    widths(ws, {"A": 26, "B": 22, "C": 14, "D": 14, "E": 40, "F": 18, "G": 3, "H": 8, "I": 9, "J": 9,
                "K": 9, "L": 9, "M": 14, "N": 12})
    ws.column_dimensions["C"].width = 44
    ws.freeze_panes = "A4"

    # ================================================================== Forecast_Waterfall
    ws = reports["Forecast_Waterfall"]
    idx = wb.sheetnames.index("Forecast_Waterfall")
    wb.remove(ws)
    ws = report_sheet(wb, "Forecast_Waterfall", "Forecast waterfall: how the customer forecast moved",
                      "Rows = forecast version week, columns = target week. Read down a column to see one week's "
                      "forecast change as it gets closer.")
    wb.move_sheet(ws, idx - wb.sheetnames.index("Forecast_Waterfall"))
    F, FS, FE = D["FC"], D["FCS"], D["FCE"]
    put(ws, "A5", "Product", bold=True)
    input_cell(ws, "B5", "VR", list_dv(ws, prod_list, "GB300 or VR"))
    name("WF_Product", "Forecast_Waterfall!$B$5")
    tgt_first, tgt_last = int(F.df.target_week.min()), int(F.df.target_week.max())
    ver_first, ver_last = int(F.df.version_week.min()), int(F.df.version_week.max())
    ntg, nver = tgt_last - tgt_first + 1, ver_last - ver_first + 1
    section(ws, "A7", "Waterfall matrix (racks)")
    put(ws, "A8", "Version wk ↓ / Target wk →", bold=True)
    ws["A8"].fill = SUB_FILL
    put(ws, "B8", f"=MIN({F.rng('target_week')})", bold=True).fill = SUB_FILL
    for j in range(1, ntg):
        put(ws, f"{L(2 + j)}8", f"={L(1 + j)}8+1", bold=True).fill = SUB_FILL
    put(ws, "A9", f"=MIN({F.rng('version_week')})", bold=True).fill = SUB_FILL
    for i in range(1, nver):
        put(ws, f"A{9 + i}", f"=A{8 + i}+1", bold=True).fill = SUB_FILL
    last_c = L(1 + ntg)
    for i in range(nver):
        r = 9 + i
        for j in range(ntg):
            c = L(2 + j)
            crit = f"{F.rng('product_id')},WF_Product,{F.rng('version_week')},$A{r},{F.rng('target_week')},{c}$8"
            put(ws, f"{c}{r}", f'=IF(COUNTIFS({crit})=0,"",SUMIFS({F.rng("qty_racks")},{crit}))', FMT_INT)
    for j in range(ntg):                       # one colour scale per target week: shows how that week's forecast moved
        c = L(2 + j)
        ws.conditional_formatting.add(f"{c}9:{c}{8 + nver}", ColorScaleRule(
            start_type="min", start_color="FFFFFF", end_type="max", end_color="5B9BD5"))
    for r in range(9, 9 + nver):
        ws[f"A{r}"].alignment = Alignment(horizontal="center")
    note(ws, f"A{9 + nver}", "Blank = that version was issued after the target week. Colour scale per target-week column: "
                             "white = lowest, blue = highest forecast for that week, so colour changes down a column are "
                             "forecast revisions.")

    r0 = 11 + nver
    section(ws, f"A{r0}", "First forecast vs final order, by target week (selected product)")
    header(ws, r0 + 1, 1, ["Target week", "First forecast (26 wks out)", "Final order (firm)", "Change (racks)",
                           "Change %", "Peak-to-trough", "No. of revisions"])
    for i in range(ntg):
        r = r0 + 2 + i
        put(ws, f"A{r}", f"={L(2 + i)}$8")
        k = f'WF_Product&"|"&A{r}'
        put(ws, f"B{r}", f"=XLOOKUP({k},{FS.rng('key')},{FS.rng('first_forecast')})", FMT_INT)
        put(ws, f"C{r}", f"=XLOOKUP({k},{FS.rng('key')},{FS.rng('firm_order')})", FMT_INT)
        put(ws, f"D{r}", f"=C{r}-B{r}", '+#,##0;-#,##0;0')
        put(ws, f"E{r}", f'=IF(B{r}=0,"n/a",D{r}/B{r})', '+0.0%;-0.0%;0.0%')
        put(ws, f"F{r}", f"=XLOOKUP({k},{FS.rng('key')},{FS.rng('peak_to_trough')})", FMT_INT)
        put(ws, f"G{r}", f"=XLOOKUP({k},{FS.rng('key')},{FS.rng('n_changes')})", FMT_INT)
    fr1, fr2 = r0 + 2, r0 + 1 + ntg
    put(ws, f"A{fr2 + 1}", "Total", bold=True)
    for c in "BCD":
        put(ws, f"{c}{fr2 + 1}", f"=SUM({c}{fr1}:{c}{fr2})", FMT_INT if c != "D" else '+#,##0;-#,##0;0', bold=True)
    put(ws, f"E{fr2 + 1}", f'=IF(B{fr2 + 1}=0,"n/a",D{fr2 + 1}/B{fr2 + 1})', '+0.0%;-0.0%;0.0%', bold=True)
    ws.conditional_formatting.add(f"E{fr1}:E{fr2 + 1}", ColorScaleRule(start_type="num", start_value=-0.5, start_color="F8696B",
                                                                         mid_type="num", mid_value=0, mid_color="FFFFFF",
                                                                         end_type="num", end_value=0.5, end_color="5B9BD5"))

    m0 = fr2 + 4
    section(ws, f"A{m0}", "Forecast error by horizon (MAPE vs final order) — both products")
    header(ws, m0 + 1, 1, ["Weeks out", "GB300 MAPE", "VR MAPE", "GB300 bias (racks)", "VR bias (racks)", "n (GB300)", "n (VR)"])
    wo_max = int(FE.df.weeks_out.max())
    for i in range(wo_max + 1):
        r = m0 + 2 + i
        put(ws, f"A{r}", f"=MIN({FE.rng('weeks_out')})+{i}" if i else f"=MIN({FE.rng('weeks_out')})")
        for col, prod, fld, fmt in (("B", "GB300", "mape_pct", FMT_PCT), ("C", "VR", "mape_pct", FMT_PCT),
                                    ("D", "GB300", "bias_racks", "0.00"), ("E", "VR", "bias_racks", "0.00"),
                                    ("F", "GB300", "n", FMT_INT), ("G", "VR", "n", FMT_INT)):
            k = f'"{prod}|"&$A{r}'
            div = "/100" if fld == "mape_pct" else ""
            put(ws, f"{col}{r}", f'=IFERROR(XLOOKUP({k},{FE.rng("key")},{FE.rng(fld)}){div},"")', fmt)
    note(ws, f"A{m0 + 3 + wo_max}", "MAPE = mean |forecast − order| ÷ order (Q3c). Reading: the further out, the less the forecast can be trusted.")
    lc = LineChart()
    lc.title, lc.y_axis.title, lc.x_axis.title = "Forecast error (MAPE) by weeks out", "MAPE", "Weeks out"
    lc.y_axis.number_format = "0%"
    lc.add_data(Reference(ws, min_col=2, max_col=3, min_row=m0 + 1, max_row=m0 + 2 + wo_max), titles_from_data=True)
    for s_ in lc.series:
        s_.smooth = False
    lc.set_categories(Reference(ws, min_col=1, min_row=m0 + 2, max_row=m0 + 2 + wo_max))
    lc.height, lc.width = 8, 18
    ws.add_chart(lc, f"I{m0}")
    bc = BarChart()
    bc.type, bc.title = "col", "First forecast vs final order (selected product)"
    bc.add_data(Reference(ws, min_col=2, max_col=3, min_row=r0 + 1, max_row=fr2), titles_from_data=True)
    bc.set_categories(Reference(ws, min_col=1, min_row=fr1, max_row=fr2))
    bc.y_axis.title, bc.x_axis.title, bc.height, bc.width = "Racks", "Target week", 8, 18
    ws.add_chart(bc, f"I{r0}")
    widths(ws, {"A": 24})
    for j in range(2, 2 + ntg):
        ws.column_dimensions[L(j)].width = 11
    ws.freeze_panes = "B9"

    # ================================================================== Shortage_Recovery
    ws = reports["Shortage_Recovery"]
    idx = wb.sheetnames.index("Shortage_Recovery")
    wb.remove(ws)
    ws = report_sheet(wb, "Shortage_Recovery", "Shortage list and recovery plan",
                      "Pick the base (as-of) week. The list is the 8-week forward shortage from Q2; past-due POs are "
                      "not counted as supply and are the expedite lever.")
    wb.move_sheet(ws, idx - wb.sheetnames.index("Shortage_Recovery"))
    S, P = D["SH"], D["PO"]
    put(ws, "A5", "Base week", bold=True)
    sh_counts = S.df.groupby("asof_week").size()
    default_week = int(sh_counts.idxmax())                    # the as-of week with the most shortages
    input_cell(ws, "B5", default_week, list_dv(ws, weeks_list, "As-of week 1-26"))
    name("SR_Week", "Shortage_Recovery!$B$5")
    put(ws, "C5", f'=COUNTIFS({S.rng("asof_week")},SR_Week)&" part(s) projected short in weeks "&(SR_Week+1)&"–"&(SR_Week+8)')
    ws["C5"].border = Border()
    ws["C5"].font = Font(bold=True, color="C00000")

    section(ws, "A7", "A. Shortage list (formula, changes with the base week)")
    labels = ["Part", "Description", "Supply type", "Supplier", "First short week", "Max shortage (units)",
              "Past-due PO qty", "Next PO week", "Lead time (wks)", "Past-due PO lines (count)"]
    header(ws, 8, 1, labels)
    n_default = int(sh_counts.get(default_week, 0))
    spill_rows = 15
    blk = S.block("part_id", "lead_time_weeks")
    dyn(ws, "A9", f"I9:I9".replace("I9:I9", f"A9:I{8 + max(n_default, 1)}"),
        f'=FILTER({blk},{S.rng("asof_week")}=SR_Week,"")')
    for r in range(9, 9 + spill_rows):
        for c in "ABCDEFGHIJ":
            ws[f"{c}{r}"].border = BOX
        for c in "FGJ":
            ws[f"{c}{r}"].number_format = FMT_INT
        put(ws, f"J{r}", f'=IF(A{r}="","",COUNTIFS({P.rng("part_id")},A{r},{P.rng("order_week")},"<="&SR_Week,'
                         f'{P.rng("promised_week")},"<="&SR_Week)-COUNTIFS({P.rng("part_id")},A{r},{P.rng("order_week")},'
                         f'"<="&SR_Week,{P.rng("promised_week")},"<="&SR_Week,{P.rng("full_receipt_week")},"<="&SR_Week))', FMT_INT)
    ws.conditional_formatting.add(f"A9:J{8 + spill_rows}", FormulaRule(formula=['AND($A9<>"",$G9>0)'], fill=YELLOW_FILL))
    note(ws, f"A{9 + spill_rows}", "Yellow row = past-due POs exist → expedite first. Past-due PO lines = POs promised by the base "
                                   "week and not fully received by then (re-derived from Data_PO).")

    g0 = 12 + spill_rows
    section(ws, f"A{g0}", "B. Recovery action log (yellow = fill in; pre-filled with the parts short in the default base week)")
    header(ws, g0 + 1, 1, ["Base week", "Part", "Description", "First short week", "Max shortage (units)",
                           "Past-due PO qty", "Next PO week", "Recovery action", "Owner", "Target resolve date", "Status"])
    dv_wk = list_dv(ws, weeks_list)
    dv_part = list_dv(ws, f"={PART.rng('part_id')}")
    dv_act = list_dv(ws, '"Expedite,Pull-in,Reallocate,Escalate to NVIDIA"', "Recovery lever")
    dv_status = list_dv(ws, '"Open,In progress,Closed"')
    dv_date = DataValidation(type="date", operator="greaterThan", formula1="DATE(2026,1,1)", allow_blank=True)
    dv_date.error = "Enter a date."
    ws.add_data_validation(dv_date)
    prefill = S.df[S.df.asof_week == default_week].part_id.tolist()
    for i in range(20):
        r = g0 + 2 + i
        input_cell(ws, f"A{r}", default_week if i < len(prefill) else None, dv_wk)
        input_cell(ws, f"B{r}", prefill[i] if i < len(prefill) else None, dv_part)
        k = f'A{r}&"|"&B{r}'
        put(ws, f"C{r}", f'=IF(B{r}="","",XLOOKUP(B{r},{PART.rng("part_id")},{PART.rng("description")}))')
        put(ws, f"D{r}", f'=IF(B{r}="","",XLOOKUP({k},{S.rng("key")},{S.rng("first_short_week")},"not short this week"))')
        put(ws, f"E{r}", f'=IF(B{r}="","",XLOOKUP({k},{S.rng("key")},{S.rng("max_shortage_qty")},""))', FMT_INT)
        put(ws, f"F{r}", f'=IF(B{r}="","",XLOOKUP({k},{S.rng("key")},{S.rng("past_due_po_qty")},""))', FMT_INT)
        put(ws, f"G{r}", f'=IF(B{r}="","",XLOOKUP({k},{S.rng("key")},{S.rng("next_po_week")},""))')
        input_cell(ws, f"H{r}", None, dv_act)
        input_cell(ws, f"I{r}", None)
        input_cell(ws, f"J{r}", None, dv_date, "yyyy-mm-dd")
        input_cell(ws, f"K{r}", None, dv_status)
        for c in "ABHIJK":
            ws[f"{c}{r}"].font = Font(color="000000")
    ws.conditional_formatting.add(f"K{g0 + 2}:K{g0 + 21}", FormulaRule(formula=[f'K{g0 + 2}="Closed"'], fill=PatternFill("solid", fgColor="C6EFCE")))
    widths(ws, {"A": 13, "B": 34, "C": 18, "D": 12, "E": 13, "F": 14, "G": 13, "H": 22, "I": 16, "J": 16, "K": 13})
    ws.column_dimensions["B"].width = 34
    ws.freeze_panes = "A4"

    # ================================================================== EO_Analysis
    ws = reports["EO_Analysis"]
    idx = wb.sheetnames.index("EO_Analysis")
    wb.remove(ws)
    E = D["EO"]
    ws = report_sheet(wb, "EO_Analysis", f"Excess & obsolete (E&O) at end of week {eo_asof}",
                      f"Obsolete = part cut out by an ECO. Excess = on hand above the next {eo_cover} weeks of need + "
                      "safety stock. USD only where a public cost estimate exists.")
    wb.move_sheet(ws, idx - wb.sheetnames.index("EO_Analysis"))
    ws["A4"] = NOTE_EO
    ws["A4"].font = Font(bold=True, color="C00000")
    section(ws, "A6", "Summary by class")
    header(ws, 7, 1, ["E&O class", "No. of parts", "E&O units", "E&O value (USD, costed parts only)", "Parts with cost data"])
    classes = ["obsolete (ECO)", "excess", "ok"]
    for i, cl in enumerate(classes):
        r = 8 + i
        put(ws, f"A{r}", cl, bold=True)
        put(ws, f"B{r}", f'=COUNTIFS({E.rng("eo_class")},A{r})', FMT_INT)
        put(ws, f"C{r}", f'=SUMIFS({E.rng("eo_units")},{E.rng("eo_class")},A{r})', FMT_INT)
        put(ws, f"D{r}", f'=SUMIFS({E.rng("eo_value_usd")},{E.rng("eo_class")},A{r})', FMT_USD)
        put(ws, f"E{r}", f'=COUNTIFS({E.rng("eo_class")},A{r},{E.rng("eo_value_usd")},"<>")', FMT_INT)
    put(ws, "A11", "Total", bold=True)
    for c in "BCDE":
        put(ws, f"{c}11", f"=SUM({c}8:{c}10)", FMT_USD if c == "D" else FMT_INT, bold=True)
    note(ws, "A12", "E&O value counts only parts with a public unit cost (HPM boards); every other part shows units only.")

    section(ws, "A14", "Part detail (sorted as in Q5: obsolete first, then E&O units)")
    hd = ["Part", "Description", "Product", "On hand", f"Need next {eo_cover} wks", "Safety stock", "E&O class",
          "E&O units", "Unit cost (USD)", "E&O value (USD)", "Weeks of cover", "Weeks since last receipt", "ECO link"]
    header(ws, 15, 1, hd)
    ECO = D["ECO"]
    n_eo = len(E.df)
    for i in range(n_eo):
        r = 16 + i
        n = f"ROWS($A$16:A{r})"
        for col, fld, fmt in (("A", "part_id", None), ("B", "description", None), ("C", "product_scope", None),
                              ("D", "qty_on_hand", FMT_INT), ("E", "need_next_13w", FMT_INT), ("F", "safety_stock", FMT_INT),
                              ("G", "eo_class", None), ("H", "eo_units", FMT_INT), ("L", "weeks_since_last_receipt", FMT_INT)):
            put(ws, f"{col}{r}", f"=INDEX({E.rng(fld)},{n})", fmt)
        put(ws, f"I{r}", f'=IF(XLOOKUP(A{r},{PART.rng("part_id")},{PART.rng("unit_cost_usd")})="","no cost data",'
                         f'XLOOKUP(A{r},{PART.rng("part_id")},{PART.rng("unit_cost_usd")}))', FMT_USD)
        put(ws, f"J{r}", f'=IF(INDEX({E.rng("eo_value_usd")},{n})="","no cost data",INDEX({E.rng("eo_value_usd")},{n}))', FMT_USD)
        put(ws, f"K{r}", f'=IF(INDEX({E.rng("weeks_of_cover")},{n})="","no demand",INDEX({E.rng("weeks_of_cover")},{n}))', FMT_1DP)
        put(ws, f"M{r}", f'=IFERROR(XLOOKUP(A{r},{ECO.rng("old_part_id")},{ECO.rng("eco_id")})&": replaced by "&'
                         f'XLOOKUP(A{r},{ECO.rng("old_part_id")},{ECO.rng("new_part_id")})&" from wk "&'
                         f'XLOOKUP(A{r},{ECO.rng("old_part_id")},{ECO.rng("cut_in_week")}),"")')
    last_eo = 15 + n_eo
    ws.conditional_formatting.add(f"A16:M{last_eo}", FormulaRule(formula=['$G16="obsolete (ECO)"'], fill=ECO_FILL, font=Font(bold=True)))
    ws.conditional_formatting.add(f"A16:M{last_eo}", FormulaRule(formula=['$G16="excess"'], fill=YELLOW_FILL))
    note(ws, f"A{last_eo + 1}", "Orange = obsolete stock created by an ECO (no future demand). Yellow = excess.")
    widths(ws, {"A": 16, "B": 44, "C": 10, "D": 11, "E": 13, "F": 12, "G": 15, "H": 11, "I": 15, "J": 16, "K": 11, "L": 13, "M": 40})
    ws.freeze_panes = "A5"

    # ================================================================== Inventory_Health
    ws = reports["Inventory_Health"]
    idx = wb.sheetnames.index("Inventory_Health")
    wb.remove(ws)
    ws = report_sheet(wb, "Inventory_Health", f"Inventory health: weeks of cover at end of week {eo_asof}",
                      f"Weeks of cover = on hand ÷ average weekly need over the next {eo_cover} weeks (latest forecast). "
                      "Red = below safety stock; yellow = between safety stock and 2× safety stock.")
    wb.move_sheet(ws, idx - wb.sheetnames.index("Inventory_Health"))
    put(ws, "A5", "Safety stock policy (weeks)", bold=True)
    put(ws, "B5", "=" + param("safety_stock_weeks"), FMT_1DP)
    put(ws, "C5", "from Data_Params (decision parameter J12)").font = NOTE_FONT
    put(ws, "A6", "Coverage horizon (weeks)", bold=True)
    put(ws, "B6", eo_cover, FMT_INT)
    put(ws, "C6", "constant from sql/queries/05_excess_obsolete.sql (coverage_weeks)").font = NOTE_FONT
    name("SS_Weeks", "Inventory_Health!$B$5")
    name("Cover_Weeks", "Inventory_Health!$B$6")
    section(ws, "E5", "Status count")
    statuses = ["Below safety stock", "Watch (< 2× safety stock)", "Healthy", "No forward demand"]
    for i, s in enumerate(statuses):
        put(ws, f"E{6 + i}", s, bold=True)
    hd = ["Part", "Description", "Product", "Supply type", "On hand", f"Need next {eo_cover} wks",
          "Avg weekly need", "Safety stock (units)", "Weeks of cover", "Status", "Weeks of cover per SQL (check)"]
    h0 = 12
    header(ws, h0, 1, hd)
    for i in range(n_eo):
        r = h0 + 1 + i
        n = f"ROWS($A${h0 + 1}:A{r})"
        put(ws, f"A{r}", f"=INDEX({E.rng('part_id')},{n})")
        put(ws, f"B{r}", f"=INDEX({E.rng('description')},{n})")
        put(ws, f"C{r}", f"=INDEX({E.rng('product_scope')},{n})")
        put(ws, f"D{r}", f'=XLOOKUP(A{r},{PART.rng("part_id")},{PART.rng("supply_type")})')
        put(ws, f"E{r}", f"=INDEX({E.rng('qty_on_hand')},{n})", FMT_INT)
        put(ws, f"F{r}", f"=INDEX({E.rng('need_next_13w')},{n})", FMT_INT)
        put(ws, f"G{r}", f"=F{r}/Cover_Weeks", FMT_1DP)
        put(ws, f"H{r}", f"=G{r}*SS_Weeks", FMT_INT)
        put(ws, f"I{r}", f'=IF(G{r}=0,"no demand",E{r}/G{r})', FMT_1DP)
        put(ws, f"J{r}", f'=IF(G{r}=0,"{statuses[3]}",IF(E{r}<H{r},"{statuses[0]}",IF(E{r}<2*H{r},"{statuses[1]}","{statuses[2]}")))')
        put(ws, f"K{r}", f'=IF(INDEX({E.rng("weeks_of_cover")},{n})="","no demand",INDEX({E.rng("weeks_of_cover")},{n}))', FMT_1DP)
    last_ih = h0 + n_eo
    for i, s in enumerate(statuses):
        put(ws, f"F{6 + i}", f'=COUNTIFS($J${h0 + 1}:$J${last_ih},E{6 + i})', FMT_INT)
    ws["E6"].fill, ws["E7"].fill = RED_FILL, YELLOW_FILL
    rng_ih = f"A{h0 + 1}:J{last_ih}"
    ws.conditional_formatting.add(rng_ih, FormulaRule(formula=[f'$J{h0 + 1}="{statuses[0]}"'], fill=RED_FILL))
    ws.conditional_formatting.add(rng_ih, FormulaRule(formula=[f'$J{h0 + 1}="{statuses[1]}"'], fill=YELLOW_FILL))
    note(ws, f"A{last_ih + 1}", "Only parts with stock on hand are listed (as in Q5). Column K repeats the SQL result as a check on column I.")
    widths(ws, {"A": 26, "B": 44, "C": 10, "D": 17, "E": 26, "F": 12, "G": 12, "H": 13, "I": 11, "J": 25, "K": 14})
    ws.freeze_panes = f"C{h0 + 1}"

    # ================================================================== Supplier_Scorecard
    ws = reports["Supplier_Scorecard"]
    idx = wb.sheetnames.index("Supplier_Scorecard")
    wb.remove(ws)
    ws = report_sheet(wb, "Supplier_Scorecard", "Supplier on-time delivery: by PO line vs by quantity",
                      "PO lines promised in weeks 1-26 and fully received. On time = received by the promised week. "
                      "Re-derived from Data_PO helper columns and checked against SQL Q4.")
    wb.move_sheet(ws, idx - wb.sheetnames.index("Supplier_Scorecard"))
    SUP, OTD = D["SUP"], D["OTD"]
    hd = ["Supplier", "Name", "Type", "PO lines", "On-time lines", "OTD by PO line", "Qty ordered", "Qty on time",
          "OTD by quantity", "Gap (qty − line, pts)", "Avg weeks late (late lines)", "Matches SQL Q4"]
    header(ws, 5, 1, hd)
    n_sup = len(SUP.df)
    for i in range(n_sup):
        r = 6 + i
        put(ws, f"A{r}", f"=INDEX({SUP.rng('supplier_id')},{i + 1})")
        put(ws, f"B{r}", f"=INDEX({SUP.rng('supplier_name')},{i + 1})")
        put(ws, f"C{r}", f"=INDEX({SUP.rng('supplier_type')},{i + 1})")
        put(ws, f"D{r}", f"=SUMIFS({P.rng('otd_in_scope')},{P.rng('supplier_id')},A{r})", FMT_INT)
        put(ws, f"E{r}", f"=SUMIFS({P.rng('otd_line_on_time')},{P.rng('supplier_id')},A{r})", FMT_INT)
        put(ws, f"F{r}", f'=IF(D{r}=0,"",E{r}/D{r})', FMT_PCT)
        put(ws, f"G{r}", f"=SUMIFS({P.rng('otd_qty_ordered')},{P.rng('supplier_id')},A{r})", FMT_INT)
        put(ws, f"H{r}", f"=SUMIFS({P.rng('otd_qty_on_time')},{P.rng('supplier_id')},A{r})", FMT_INT)
        put(ws, f"I{r}", f'=IF(G{r}=0,"",H{r}/G{r})', FMT_PCT)
        put(ws, f"J{r}", f"=(I{r}-F{r})*100", '+0.0;-0.0;0.0')
        put(ws, f"K{r}", f'=IFERROR(AVERAGEIFS({P.rng("weeks_late")},{P.rng("supplier_id")},A{r},{P.rng("weeks_late")},">0"),"")', "0.00")
        put(ws, f"L{r}", f'=IF(AND(ROUND(F{r}*100,1)=XLOOKUP(A{r},{OTD.rng("supplier_id")},{OTD.rng("otd_line_pct")}),'
                         f'ROUND(I{r}*100,1)=XLOOKUP(A{r},{OTD.rng("supplier_id")},{OTD.rng("otd_qty_pct")}),'
                         f'XLOOKUP(A{r},{OTD.rng("supplier_id")},{OTD.rng("po_lines")})=D{r}),"✓ matches","✗ check")')
    tr = 6 + n_sup
    put(ws, f"A{tr}", "All suppliers", bold=True)
    for c in "DEGH":
        put(ws, f"{c}{tr}", f"=SUM({c}6:{c}{tr - 1})", FMT_INT, bold=True)
    put(ws, f"F{tr}", f"=E{tr}/D{tr}", FMT_PCT, bold=True)
    put(ws, f"I{tr}", f"=H{tr}/G{tr}", FMT_PCT, bold=True)
    put(ws, f"J{tr}", f"=(I{tr}-F{tr})*100", '+0.0;-0.0;0.0', bold=True)
    ws.conditional_formatting.add(f"J6:J{tr - 1}", FormulaRule(formula=["ABS(J6)>=20"], fill=YELLOW_FILL, font=Font(bold=True)))
    ws.conditional_formatting.add(f"F6:F{tr - 1}", ColorScaleRule(start_type="min", start_color="F8696B", end_type="max", end_color="63BE7B"))
    ws.conditional_formatting.add(f"I6:I{tr - 1}", ColorScaleRule(start_type="min", start_color="F8696B", end_type="max", end_color="63BE7B"))

    n0 = tr + 2
    section(ws, f"A{n0}", "Why NVIDIA's two OTD numbers differ so much")
    nv_row = 6 + list(SUP.df.supplier_id).index("SUP-NV")
    put(ws, f"A{n0 + 1}", f'="NVIDIA: "&TEXT(F{nv_row},"0.0%")&" of PO lines on time, but "&TEXT(I{nv_row},"0.0%")&'
                          f'" of quantity on time (gap "&TEXT(J{nv_row},"0.0")&" pts)."', box=False)
    ws[f"A{n0 + 1}"].font = Font(bold=True)
    note(ws, f"A{n0 + 2}", "NVIDIA-supplied material is allocated: about 95% of each PO line arrives in the promised week "
                           "(scenario parameter nvidia_allocation_rate = 0.95) and the remainder arrives in later weeks.")
    note(ws, f"A{n0 + 3}", "A line only counts as on time when 100% has arrived, so almost every NVIDIA line is 'late' by line count "
                           "while almost all of the quantity is on time.")
    put(ws, f"A{n0 + 4}", f'="Data check: late NVIDIA lines finish on average "&TEXT(K{nv_row},"0.00")&" weeks after the promised '
                          f'week (the simulation lets the remainder trickle in for up to 3 weeks)."', box=False)
    ws[f"A{n0 + 4}"].font = NOTE_FONT
    note(ws, f"A{n0 + 5}", "Takeaway: report NVIDIA OTD by quantity for build planning and by line for supplier-performance "
                           "reviews; line OTD alone overstates the material risk. 需進一步確認 whether the customer contract "
                           "measures OTD by line or by quantity.")

    bc = BarChart()
    bc.type, bc.title = "bar", "OTD by PO line vs by quantity"
    bc.add_data(Reference(ws, min_col=6, min_row=5, max_row=tr - 1), titles_from_data=True)
    bc.add_data(Reference(ws, min_col=9, min_row=5, max_row=tr - 1), titles_from_data=True)
    bc.set_categories(Reference(ws, min_col=1, min_row=6, max_row=tr - 1))
    bc.x_axis.number_format = "0%"
    bc.height, bc.width = 9, 16
    ws.add_chart(bc, "N5")

    p0 = n0 + 8
    section(ws, f"A{p0}", "Pivot table: PO lines and quantity by supplier (source Data_PO, refreshes when the file opens)")
    note(ws, f"A{p0 + 1}", "Cross-check of the formula table above. Right-click → Refresh after changing data.")
    add_pivot(ws, D["PO"], anchor_row=p0 + 3, supplier_ids=sorted(P.df.supplier_id.dropna().unique()))
    widths(ws, {"A": 14, "B": 44, "C": 13, "D": 16, "E": 16, "F": 16, "G": 16, "H": 16, "I": 14, "J": 13, "K": 14, "L": 15})
    ws.freeze_panes = "C6"

    # ================================================================== Weekly_KPI
    ws = reports["Weekly_KPI"]
    idx = wb.sheetnames.index("Weekly_KPI")
    wb.remove(ws)
    ws = report_sheet(wb, "Weekly_KPI", "Weekly KPIs by product",
                      "OTD (FIFO), backlog, CTB attainment and first-pass yield, from Q8. Blank = not defined that week "
                      "(no racks due / built).")
    wb.move_sheet(ws, idx - wb.sheetnames.index("Weekly_KPI"))
    K = D["KPI"]
    metrics = [("otd_pct", "OTD", FMT_PCT, True), ("backlog_racks", "Backlog (racks)", FMT_INT, False),
               ("ctb_attainment_pct", "CTB attainment", FMT_PCT, True), ("first_pass_yield_pct", "First-pass yield", FMT_PCT, True)]
    ws.merge_cells("C5:F5")
    ws.merge_cells("G5:J5")
    put(ws, "C5", "GB300", bold=True).fill = SUB_FILL
    put(ws, "G5", "VR (Vera Rubin)", bold=True).fill = SUB_FILL
    header(ws, 6, 1, ["Week", "Week start"] + [m[1] for m in metrics] * 2)
    for i in range(26):
        r = 7 + i
        put(ws, f"A{r}", f"=INDEX({WK.rng('week_no')},{i + 1})")
        put(ws, f"B{r}", f"=INDEX({WK.rng('week_start')},{i + 1})", "yyyy-mm-dd")
        for p_i, prod in enumerate(("GB300", "VR")):
            for m_i, (fld, _, fmt, pct) in enumerate(metrics):
                c = L(3 + p_i * 4 + m_i)
                crit = f'{K.rng("week_no")},$A{r},{K.rng("product_id")},"{prod}"'
                div = "/100" if pct else ""
                put(ws, f"{c}{r}", f'=IF(COUNTIFS({crit},{K.rng(fld)},"<>")=0,"",SUMIFS({K.rng(fld)},{crit}){div})', fmt)
    put(ws, "A33", "Average", bold=True)
    for j in range(3, 11):
        c = L(j)
        put(ws, f"{c}33", f'=IFERROR(AVERAGE({c}7:{c}32),"")', ws[f"{c}7"].number_format, bold=True)
    note(ws, "A34", "Average = simple mean of the weekly values shown (blank weeks excluded).")
    for c in ("C", "E", "F", "G", "I", "J"):
        ws.conditional_formatting.add(f"{c}7:{c}32", FormulaRule(formula=[f'AND(ISNUMBER({c}7),{c}7<0.8)'], fill=RED_FILL))
    note(ws, "A35", "Red = below 80% (formatting threshold only, not a target from the data).")
    # charts read straight from Data_KPI so that undefined weeks are gaps, not zeros
    g1, g2 = K.rows_where(product_id="GB300")
    v1, v2 = K.rows_where(product_id="VR")
    kws = wb["Data_KPI"]
    for n_i, (fld, title, fmt, pct) in enumerate(metrics):
        lc = LineChart()
        lc.title = title + (" (%)" if pct else "")
        col = K.cols[fld]
        for (a, b), lab in (((g1, g2), "GB300"), ((v1, v2), "VR")):
            s = Series(Reference(kws, min_col=col, min_row=a, max_row=b), title=lab)
            s.smooth = False
            lc.series.append(s)
        lc.set_categories(Reference(kws, min_col=K.cols["week_no"], min_row=g1, max_row=g2))
        lc.display_blanks = "gap"
        lc.x_axis.title, lc.y_axis.title = "Week", "%" if pct else "Racks"
        lc.height, lc.width = 7, 13
        ws.add_chart(lc, f"{'L' if n_i % 2 == 0 else 'T'}{5 + (n_i // 2) * 15}")
    widths(ws, {"A": 7, "B": 11, **{L(j): 11 for j in range(3, 11)}})
    ws.freeze_panes = "C7"

    # ================================================================== Cover
    build_cover(cover, wb, D, eo_asof)

    wb.calculation.fullCalcOnLoad = True
    for n in wb.sheetnames:
        wb[n].sheet_view.zoomScale = 90
    wb.active = 0
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    mark_dynamic_arrays(out)
    print(f"Wrote {out}  ({len(wb.sheetnames)} sheets)")


def add_pivot(ws, po: DataSheet, anchor_row: int, supplier_ids: list[str]):
    """Pivot: rows = supplier_id; values = sum of the four OTD helper columns. refreshOnLoad builds it in Excel."""
    fields = list(po.cols)                                        # all Data_PO columns incl. helpers, in order
    ncol = len(fields)
    src = f"A3:{L(ncol)}{po.last}"
    cfs = []
    for f in fields:
        if f == "supplier_id":
            si = SharedItems(_fields=[Text(v=s) for s in supplier_ids], count=len(supplier_ids))
        else:
            si = SharedItems()
        cfs.append(CacheField(name=f, numFmtId=0, sharedItems=si))
    cache = CacheDefinition(cacheSource=CacheSource(type="worksheet", worksheetSource=WorksheetSource(ref=src, sheet=po.name)),
                            cacheFields=cfs, refreshOnLoad=True, saveData=False, createdVersion=6, refreshedVersion=6,
                            minRefreshableVersion=3, recordCount=0)
    data_cols = [("otd_in_scope", "PO lines"), ("otd_line_on_time", "On-time lines"),
                 ("otd_qty_ordered", "Qty ordered"), ("otd_qty_on_time", "Qty on time")]
    sup_idx = fields.index("supplier_id")
    pfs = []
    for i, f in enumerate(fields):
        if i == sup_idx:
            items = [FieldItem(x=k) for k in range(len(supplier_ids))] + [FieldItem(t="default")]
            pfs.append(PivotField(axis="axisRow", showAll=False, items=items))
        elif f in dict(data_cols):
            pfs.append(PivotField(dataField=True, showAll=False))
        else:
            pfs.append(PivotField(showAll=False))
    n = len(supplier_ids)
    ref = f"A{anchor_row}:{L(1 + len(data_cols))}{anchor_row + n + 1}"
    t = TableDefinition(name="PivotOTD", cacheId=1, dataCaption="Values", updatedVersion=6, minRefreshableVersion=3,
                        createdVersion=6, applyNumberFormats=False, applyBorderFormats=False, applyFontFormats=False,
                        applyPatternFormats=False, applyAlignmentFormats=False, applyWidthHeightFormats=True,
                        useAutoFormatting=True, itemPrintTitles=True, indent=0, outline=True, outlineData=True,
                        multipleFieldFilters=False, rowHeaderCaption="Supplier",
                        location=Location(ref=ref, firstHeaderRow=0, firstDataRow=1, firstDataCol=1),
                        pivotFields=pfs, rowFields=[RowColField(x=sup_idx)],
                        rowItems=[RowColItem(x=[0] if k == 0 else [k]) for k in range(n)] + [RowColItem(t="grand", x=[0])],
                        colFields=[RowColField(x=-2)],
                        colItems=[RowColItem(x=[0])] + [RowColItem(i=k, x=[k]) for k in range(1, len(data_cols))],
                        dataFields=[DataField(name=f"Sum of {lab}", fld=fields.index(f), baseField=0, baseItem=0)
                                    for f, lab in data_cols])
    t.pivotTableStyleInfo = PivotTableStyle(name="PivotStyleMedium2", showRowHeaders=True, showColHeaders=True,
                                            showRowStripes=False, showColStripes=False, showLastColumn=True)
    t.cache = cache
    ws._pivots.append(t)


def build_cover(ws, wb, D, eo_asof):
    ws.sheet_properties.tabColor = GREY_TAB
    landscape(ws)
    ws.sheet_view.showGridLines = False
    ws["A1"] = BANNER
    ws["A1"].font = BANNER_FONT
    ws["A2"] = "AI Rack Material Planning Workbook — GB300 NVL72 & Vera Rubin NVL72"
    ws["A2"].font = Font(bold=True, size=16, color="1F3864")
    lines = [
        ("A4", "What this is", SECTION_FONT),
        ("A5", "The weekly workbook a material planner uses at a simulated AI-rack plant: clear-to-build, forecast "
               "review, shortage recovery, E&O, inventory health, supplier performance and KPIs.", None),
        ("A6", "All operating data is simulated (scenario mid). Rack BOMs follow public NVIDIA / Lenovo specs. "
               "Nothing here is company-internal data.", NOTE_FONT),
        ("A8", "How to use", SECTION_FONT),
        ("A9", "1. Light-yellow cells are inputs: pick the week / product from the drop-downs (CTB_Report, "
               "Forecast_Waterfall, Shortage_Recovery) or fill in the recovery plan.", None),
        ("A10", "2. Every number on a report sheet is a formula over the Data_ sheets. Do not overwrite white cells.", None),
        ("A11", "3. To refresh: re-run src/export_for_excel.py and src/build_workbook.py (see README).", None),
        ("A12", "4. Needs Excel 365 / Excel 2021+ (XLOOKUP, FILTER, SORTBY, SEQUENCE, MINIFS). If the file opens in "
                "Protected View, click Enable Editing so formulas recalculate and the pivot table refreshes.", None),
    ]
    for ref, text, font in lines:
        ws[ref] = text
        if font:
            ws[ref].font = font
    ws["A14"] = "Sheet directory"
    ws["A14"].font = SECTION_FONT
    header(ws, 15, 1, ["Sheet", "Group", "What it answers"])
    directory = [
        ("CTB_Report", "Report", "How many racks can we build this week, which part gates it, and the top 5 constraints."),
        ("Forecast_Waterfall", "Report", "How much the forecast moved per target week, first forecast vs final order, error by horizon."),
        ("Shortage_Recovery", "Report", "Which parts run short in the next 8 weeks, past-due POs to expedite, and the recovery action log."),
        ("EO_Analysis", "Report", f"Excess & obsolete stock at week {eo_asof}, incl. stock made obsolete by the ECO."),
        ("Inventory_Health", "Report", "Weeks of cover per part vs safety stock (red / yellow / healthy)."),
        ("Supplier_Scorecard", "Report", "On-time delivery by PO line vs by quantity per supplier, with a pivot table cross-check."),
        ("Weekly_KPI", "Report", "Weekly OTD, backlog, CTB attainment and first-pass yield, GB300 vs VR."),
    ] + [(n, "Data", wb[n]["A2"].value.replace("Source: ", "").split(" — ")[0]) for n in wb.sheetnames if n.startswith("Data_")]
    for i, (sheet, grp, what) in enumerate(directory, 16):
        c = ws.cell(i, 1, sheet)
        c.hyperlink = f"#'{sheet}'!A1"
        c.font = Font(color="0563C1", underline="single")
        ws.cell(i, 2, grp)
        ws.cell(i, 3, what)
        for j in (1, 2, 3):
            ws.cell(i, j).border = BOX
    r = 16 + len(directory) + 1
    ws[f"A{r}"] = "Data sources"
    ws[f"A{r}"].font = SECTION_FONT
    src_lines = [
        "PostgreSQL database rack_scm (schema scm), built by src/generate_data.py --scenario mid + src/etl_load.py.",
        "src/export_for_excel.py runs sql/queries/01-08 and a few base tables → excel/data/*.csv → Data_ sheets.",
        "Q2 (shortage) is run once per as-of week 1-26; Q1's 'avail' step is exported per part for the top-5 table.",
        "Assumptions, sources and limitations: docs/assumptions.md. Key limits: no MOQ (E&O understated), "
        "single sourcing (shortages overstated), weekly buckets.",
    ]
    for k, t in enumerate(src_lines, 1):
        ws[f"A{r + k}"] = t
    ws[f"A{r + len(src_lines) + 2}"] = "Database scenario:"
    ws[f"A{r + len(src_lines) + 2}"].font = Font(bold=True)
    ws[f"B{r + len(src_lines) + 2}"] = fx(f'=XLOOKUP("scenario",{D["PAR"].rng("param_name")},{D["PAR"].rng("param_value")})')
    ws[f"A{r + len(src_lines) + 3}"] = "Tab colours: grey = guide, blue = reports, white = data."
    ws[f"A{r + len(src_lines) + 3}"].font = NOTE_FONT
    widths(ws, {"A": 22, "B": 10, "C": 110})
    ws.freeze_panes = "A3"


# ----------------------------------------------------------------------------- dynamic-array metadata
METADATA_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
    '<metadata xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
    'xmlns:xda="http://schemas.microsoft.com/office/spreadsheetml/2017/dynamicarray">'
    '<metadataTypes count="1"><metadataType name="XLDAPR" minSupportedVersion="120000" copy="1" pasteAll="1" '
    'pasteValues="1" merge="1" splitFirst="1" rowColShift="1" clearFormats="1" clearComments="1" assign="1" '
    'coerce="1" cellMeta="1"/></metadataTypes>'
    '<futureMetadata name="XLDAPR" count="1"><bk><extLst><ext uri="{bdbb8cdc-fa1e-496e-a857-3c3f30c029c3}">'
    '<xda:dynamicArrayProperties fDynamic="1" fCollapsed="0"/></ext></extLst></bk></futureMetadata>'
    '<cellMetadata count="1"><bk><rc t="1" v="0"/></bk></cellMetadata></metadata>'
)


def mark_dynamic_arrays(path: Path):
    """Turn openpyxl's array formulas into Excel 365 dynamic arrays (cm="1"), so they spill without {} or '@'."""
    tmp = Path(tempfile.mkdtemp()) / path.name
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.startswith("xl/worksheets/sheet") and item.filename.endswith(".xml"):
                data = re.sub(rb'<c r="([A-Z]+\d+)"((?: [a-z]+="[^"]*")*)><f t="array"',
                              lambda m: b'<c r="' + m.group(1) + b'"' + m.group(2) + b' cm="1"><f t="array"', data)
            elif item.filename == "[Content_Types].xml":
                data = data.replace(b"</Types>", b'<Override PartName="/xl/metadata.xml" ContentType="application/'
                                    b'vnd.openxmlformats-officedocument.spreadsheetml.sheetMetadata+xml"/></Types>')
            elif item.filename == "xl/_rels/workbook.xml.rels":
                data = data.replace(b"</Relationships>", b'<Relationship Id="rIdMeta1" Type="http://schemas.openxmlformats.org/'
                                    b'officeDocument/2006/relationships/sheetMetadata" Target="metadata.xml"/></Relationships>')
            zout.writestr(item, data)
        zout.writestr("xl/metadata.xml", METADATA_XML)
    shutil.move(tmp, path)


# ----------------------------------------------------------------------------- cached values
def recalc(path: Path, soffice: str) -> Path:
    """Recalculate a copy with LibreOffice (headless) and return the path of the recalculated file."""
    outdir = Path(tempfile.mkdtemp())
    subprocess.run([soffice, "--headless", "--calc", "--convert-to", "xlsx", "--outdir", str(outdir), str(path)],
                   check=True, capture_output=True, timeout=600)
    out = outdir / path.name
    if not out.exists():
        raise RuntimeError(f"LibreOffice did not produce {out}")
    return out


def _xml_value(v):
    from xml.sax.saxutils import escape
    if isinstance(v, bool):
        return ' t="b"', "1" if v else "0"
    if isinstance(v, (int, float)):
        return "", repr(float(v)) if isinstance(v, float) else str(v)
    if isinstance(v, (datetime.datetime, datetime.date)):
        from openpyxl.utils.datetime import to_excel
        return "", repr(float(to_excel(v)))
    if isinstance(v, str) and v in ("#N/A", "#REF!", "#VALUE!", "#NAME?", "#DIV/0!", "#NUM!", "#NULL!"):
        return ' t="e"', v
    return ' t="str"', escape(str(v))


def store_cached_values(path: Path, soffice: str):
    """Write LibreOffice-calculated results into the formula cells as cached values, so the report sheets show
    numbers even where Excel does not recalculate (Protected View, previews). Excel still recalculates on load."""
    from openpyxl import load_workbook
    calc = load_workbook(recalc(path, soffice), data_only=True)
    names = calc.sheetnames
    tmp = Path(tempfile.mkdtemp()) / path.name
    cell_re = re.compile(rb'<c r="([A-Z]+)(\d+)"([^>]*?)(?: t="[a-z]+")?>(<f[^>]*>.*?</f>|<f[^>]*/>)?<v></v></c>'
                         rb'|<c r="([A-Z]+)(\d+)"([^>]*?) t="n"></c>', re.S)
    with zipfile.ZipFile(path) as zin, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            m = re.fullmatch(r"xl/worksheets/sheet(\d+)\.xml", item.filename)
            if m:
                ws = calc[names[int(m.group(1)) - 1]]

                def sub(mm):
                    if mm.group(1):
                        col, row, attrs, f = mm.group(1), mm.group(2), mm.group(3), mm.group(4) or b""
                    else:
                        col, row, attrs, f = mm.group(5), mm.group(6), mm.group(7), b""
                    v = ws[f"{col.decode()}{row.decode()}"].value
                    if v is None:
                        return mm.group(0)
                    t, val = _xml_value(v)
                    return (b'<c r="' + col + row + b'"' + attrs + t.encode() + b">" + f +
                            b"<v>" + val.encode() + b"</v></c>")
                data = cell_re.sub(sub, data)
            zout.writestr(item, data)
    shutil.move(tmp, path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(ROOT / "excel" / "data"))
    ap.add_argument("--out", default=str(ROOT / "excel" / "AI_Rack_Material_Planning.xlsx"))
    ap.add_argument("--soffice", default=os.environ.get("SOFFICE"),
                    help="LibreOffice >= 24.8 executable; if given, calculated values are cached in the file")
    a = ap.parse_args()
    build(Path(a.data), Path(a.out))
    if a.soffice:
        store_cached_values(Path(a.out), a.soffice)
        print(f"Cached calculated values from {a.soffice}")
    else:
        print("No --soffice/SOFFICE given: formulas have no cached values (Excel calculates them when the file opens)")


if __name__ == "__main__":
    main()
