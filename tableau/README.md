# Tableau dashboards: step-by-step build guide (week 3)

Four dashboards for the plant's weekly review, built in Tableau from the CSV files in [`data/`](data/). Every number in them comes from the SQL queries (or, for page 4, from `src/sensitivity.py`), so each dashboard can be checked against the query results. The "Check your numbers" table under each dashboard lists the values you should see.

| # | Dashboard | Audience | Question it answers |
|---|---|---|---|
| 1 | Executive KPIs | Plant management | Are we shipping on time, and what is holding us back? |
| 2 | Shortage & Recovery | Material planner | Which parts run short next, and what is the recovery action? |
| 3 | Inventory Health | Planner, coordinator | Where is cover too thin or too thick, and do ERP and MES agree? |
| 4 | Sensitivity | Management, planner | Which assumptions change the answer, and how much safety stock is worth it? |

> All data is simulated (see [`../docs/assumptions.md`](../docs/assumptions.md)). It is safe to publish on Tableau Public.

---

## 0. Set up

1. Install **Tableau Desktop Public Edition** (free) from [tableau.com/products/public/download](https://www.tableau.com/products/public/download). It can now save `.twbx` files locally as well as publish to Tableau Public. As a student you can also get a free full Tableau Desktop licence through the Tableau for Students programme; the steps below are the same.
2. Clone the repo, or download the `tableau/data/` folder.
3. Open Tableau. Under **Connect > To a File > Text file**, open `kpi_weekly.csv`. This is your first data source.
4. Add the other files as **separate data sources** (Data > New Data Source > Text file), one per CSV, as you need them. Do not join them: each dashboard sheet uses one source, which keeps the numbers identical to the SQL.
5. Tableau renames fields automatically: `otd_pct` shows as **Otd Pct**, `asof_week` as **Asof Week**. The formulas below use those names.
6. After connecting a file, check in the Data Source tab that week numbers are **Number (whole)** and `week_start` is a **Date**.

Rebuild the CSVs at any time (needs PostgreSQL with the mid scenario loaded):

```bash
python src/export_for_tableau.py          # dashboard extracts from the SQL queries
python src/sensitivity.py                 # sensitivity tables (about 1 minute)
python tests/validate_tableau_data.py     # 16 checks
```

### Data sources

| File | Grain (one row per) | Used on |
|---|---|---|
| `kpi_weekly.csv` | week x product | 1 |
| `ctb_weekly.csv` | week x product | 1 (optional) |
| `shortage_list.csv` | as-of week x part that runs short | 2 |
| `ctb_part_availability.csv` | week x product x part | 2 |
| `supplier_otd.csv` | supplier | 2 |
| `inventory_health_weekly.csv` | week x part | 3 |
| `excess_obsolete.csv` | part (at week 26) | 3 |
| `erp_mes_root_causes.csv` | part x gap episode | 3 |
| `sensitivity_summary.csv` | parameter x level x product x KPI | 4 |
| `safety_stock_curve.csv` | safety stock weeks x product | 4 |
| `parts.csv`, `bonepile_weekly.csv`, `erp_mes_gaps.csv`, `sensitivity_runs.csv` | reference / extra | optional |

### Style rules for all four dashboards

- Size: **Dashboard > Size > Fixed, 1200 x 800**.
- Product colours, used everywhere: **GB300 = blue `#4E79A7`**, **VR = orange `#F28E2B`**.
- Status colours: red `#C0392B` = act now, amber `#E6A23C` = watch, green `#2E8B57` = fine, grey `#BAB0AC` = no data / not applicable.
- Title of each dashboard = the question it answers. Add a footnote: *"Simulated data. Source: github.com/loying1005/ai-rack-supply-planning"*.

---

## 1. Executive KPIs

**Layout**

```
+----------------------------------------------------------------------+
| Title                                   [Week: 26]  [Product filter] |
| [ OTD % ]   [ CTB attainment % ]   [ First-pass yield % ]  [ Backlog ]|
| OTD % by week (line)            | Racks built vs build target (bars) |
| Backlog by week (area)          | Top gating parts (bars)            |
+----------------------------------------------------------------------+
```

**Data source:** `kpi_weekly.csv`

**Parameter.** Right-click in the Data pane > Create Parameter: name **Week**, Integer, Range 1 to 26, step 1, current value 26. Right-click it > Show Parameter.

**Calculated fields** (Analysis > Create Calculated Field):

| Name | Formula | Format |
|---|---|---|
| On-time Racks | `ROUND(ZN([Otd Pct]) * [Racks Due] / 100)` | number |
| OTD % | `SUM([On-time Racks]) / SUM([Racks Due])` | percentage, 1 dp |
| CTB Attainment % | `SUM(IIF([Ctb Racks] < [Build Target], [Ctb Racks], [Build Target])) / SUM([Build Target])` | percentage, 1 dp |
| Racks Passed | `ZN([First Pass Yield Pct]) * [Racks Built] / 100` | number |
| First-pass Yield % | `SUM([Racks Passed]) / SUM([Racks Built])` | percentage, 1 dp |
| Backlog @ Week | `SUM(IF [Week No] = [Week] THEN [Backlog Racks] END)` | number |
| Up To Week | `[Week No] <= [Week]` | boolean |

Why the weighted formulas: averaging the weekly `Otd Pct` column would give a week with 2 racks the same weight as a week with 30. Summing racks first gives the true rate, and it matches the SQL.

**Sheets**

1. **BAN OTD.** Drag **OTD %** to Text. Drag **Up To Week** to Filters, keep True. Format the text large (28 pt). Repeat for **BAN CTB** (CTB Attainment %), **BAN FPY** (First-pass Yield %) and **BAN Backlog** (Backlog @ Week; no Up To Week filter needed).
2. **OTD trend.** Columns: **Week Start** (right-click > Exact Date, Continuous). Rows: **OTD %**. Colour: **Product Id**. Filter **Up To Week** = True. Optional: create a parameter **OTD Target** (Float, 0.90) and add it as a reference line (Analytics > Reference Line > Value = OTD Target). The target is your own choice; it is not in the data.
3. **Build vs target.** Columns: **Week No** (discrete). Rows: **Build Target** and **Racks Built**; right-click the second axis > Dual Axis, Synchronize Axis. Mark type: Bar for Racks Built, Line for Build Target. Colour: **Product Id**. Weeks where the line is above the bar are lost builds.
4. **Backlog.** Columns: **Week Start** (exact date). Rows: **SUM(Backlog Racks)**. Mark type: Area. Colour: **Product Id**.
5. **Top gating parts.** Rows: **Gating Part Id** (filter out Null). Columns: **CNT(Gating Part Id)** (rename the axis "Weeks gating"). Colour: **Product Id**. Sort descending. Tooltip: **Gating Part Description**.

**Dashboard.** New Dashboard, size 1200 x 800. Drag a Horizontal container for the four BANs, then the four charts in a 2 x 2 grid. Show the **Week** parameter. On the OTD trend sheet, click the **Product Id** colour legend > Filter, then set the filter to Apply to Worksheets > All Using This Data Source.

**Check your numbers** (Week = 26)

| | Both | GB300 | VR |
|---|---|---|---|
| OTD % | 70.4% | 81.5% | 6.0% |
| CTB attainment % | 82.3% | 94.0% | 44.1% |
| First-pass yield % | 91.8% | 94.1% | 74.2% |
| Backlog @ week 26 | 29 racks | 3 | 26 |

**Story to tell:** GB300 is a mature line at 81% on-time. VR is in ramp: almost every VR rack ships late because the manifold, busbar, cold plate and PSU take turns gating the build (15 of 26 weeks are material-short), and VR first-pass yield is 20 points below GB300.

---

## 2. Shortage & Recovery

**Layout**

```
+----------------------------------------------------------------------+
| Title                         [As-of Week: 18]  [CTB Product: GB300] |
| Shortage list with recovery action (table, colour = urgency)          |
| Shortage timeline (Gantt)       | CTB constraints: 10 tightest parts |
|                                 | Supplier OTD: by line vs by qty    |
+----------------------------------------------------------------------+
```

**Parameters**
- **As-of Week**: Integer, range 1-26, current value 18.
- **CTB Product**: String, list GB300, VR.

**Data source A:** `shortage_list.csv`

| Name | Formula |
|---|---|
| Is As-of Week | `[Asof Week] = [As-of Week]` |
| Weeks To Short | `[First Short Week] - [Asof Week]` |
| Urgency | `IF [Weeks To Short] <= 2 THEN "Critical (<= 2 wks)" ELSEIF [Weeks To Short] <= 4 THEN "High (3-4 wks)" ELSE "Watch (5+ wks)" END` |
| New PO In Time? | `IIF([Lead Time Weeks] <= [Weeks To Short], "Yes", "No - lead time too long")` |
| Recovery Action | see below |

```
IF [Past Due Po Qty] >= [Max Shortage Qty] THEN "Expedite past-due PO (covers the gap)"
ELSEIF [Past Due Po Qty] > 0 THEN "Expedite past-due PO + pull in next PO"
ELSEIF [Next Po Week] <= [First Short Week] THEN "Pull in / increase next PO"
ELSE "Escalate: no supply before the short week"
END
```

This mirrors how the SQL treats supply: past-due POs are *not* counted as supply in the projection (their arrival is uncertain), so they are the first expedite lever.

1. **Shortage list.** Filter **Is As-of Week** = True. Rows: **Part Id**, **Description**, **Supplier Name**, **Recovery Action**, **New PO In Time?**. Measures as text (drag to the table): **First Short Week**, **Max Shortage Qty**, **Past Due Po Qty**, **Next Po Week**. Colour: **Urgency** (red / amber / green).
2. **Shortage timeline.** Filter **Is As-of Week** = True. Rows: **Part Id**. Columns: **MIN(Asof Week)** (continuous). Mark type: Gantt Bar. Size: **SUM(Weeks To Short)**. Colour: **Urgency**. Label: **First Short Week**. Each bar runs from today to the week the part runs out.

**Data source B:** `ctb_part_availability.csv`

| Name | Formula |
|---|---|
| Is CTB Week | `[Week No] = [As-of Week] AND [Product Id] = [CTB Product]` |
| Short For Demand | `IIF([Racks Supported] < [Demand To Build], "Short", "OK")` |

3. **CTB constraints.** Filter **Is CTB Week** = True. Rows: **Part Id**, sorted ascending by **SUM(Racks Supported)**. Columns: **SUM(Racks Supported)**. Colour: **Short For Demand** (Short = red, OK = grey). Add a filter on **Part Id** > Top > Bottom 10 by SUM(Racks Supported). Analytics pane > Reference Line > Per Pane > **AVG(Demand To Build)**, label "Demand". The part at the top is the gating part.

**Data source C:** `supplier_otd.csv`

4. **Supplier OTD.** Rows: **Supplier Name**. Columns: **Measure Values**, with only **Otd Line Pct** and **Otd Qty Pct** in the Measure Values card. Colour: **Measure Names**. Annotate the NVIDIA bar: *0% of lines on time but 94.8% of quantity: allocations arrive partially on the promised week, so no line is ever complete on time.*

**Dashboard.** Shortage list across the top, the other three below. Show both parameters.

**Check your numbers** (As-of Week = 18)

| Part | First short week | Max shortage | Past-due PO qty | Recovery action |
|---|---|---|---|---|
| GB3-PSU | 19 | 312 | 2,200 | Expedite past-due PO (covers the gap) |
| VR2-CPL-B | 20 | 5 | 0 | Pull in / increase next PO |
| VR2-CDU | 24 | 5 | 4 | Expedite past-due PO + pull in next PO |

---

## 3. Inventory Health

**Layout**

```
+----------------------------------------------------------------------+
| Title                                [Product scope filter]          |
| Weeks of cover heatmap: part x week (colour = status)                 |
| Cover trend for the selected part | Status mix at week 26            |
| E&O at week 26                    | ERP vs MES: root causes          |
+----------------------------------------------------------------------+
```

**Data source A:** `inventory_health_weekly.csv`. Weeks of cover = MES on-hand / average weekly need over the next 13 weeks, using the forecast the planner had that week. Status was computed in SQL (`sql/tableau/inventory_health_weekly.sql`).

| Name | Formula |
|---|---|
| 2x Safety Stock | `2 * [Safety Stock Weeks]` |
| Has ERP Gap | `[Erp Minus Mes] <> 0` |

1. **Cover heatmap.** Rows: **Part Id**. Columns: **Week No** (discrete). Mark type: Square. Colour: **Cover Status** with Below safety stock = red, Watch (< 2x safety stock) = amber, Healthy = green, No forward demand = grey. Text: **Weeks Of Cover**. Filter: **Product Scope** (show filter).
2. **Cover trend.** Columns: **Week No** (continuous). Rows: **AVG(Weeks Of Cover)**. Reference lines: **AVG(Safety Stock Weeks)** (label "Safety stock") and **AVG(2x Safety Stock)** (label "2x safety stock"). Filter **Part Id** to one part for now (the dashboard action will drive it).
3. **Status mix wk 26.** Filter **Week No** = 26. Rows: **Cover Status**. Columns: **CNTD(Part Id)**. Same status colours.
4. **ERP vs MES (optional bar).** Filter **Has ERP Gap** = True. Columns: **Week No**. Rows: **SUM(Erp Minus Mes)**. Colour: **Part Id**. Shows when book and physical stock disagree.

**Data source B:** `excess_obsolete.csv`

5. **E&O.** Filter **Eo Units** > 0. Rows: **Part Id**. Columns: **SUM(Eo Units)**. Colour: **Eo Class**. Caption: *Lot-for-lot ordering (no MOQ data) understates E&O; the only E&O here is obsolete rev-A stock after the cold-plate ECO.*

**Data source C:** `erp_mes_root_causes.csv`

6. **Root causes.** Text table: **Part Id**, **From Week**, **To Week**, **Diff Units**, **Likely Root Cause**.

**Dashboard actions.** Dashboard > Actions > Add Action > Filter: source sheet **Cover heatmap**, target **Cover trend**, run on Select, field **Part Id**. Clicking a red cell then shows that part's trend.

**Check your numbers** (week 26)

| Status | Parts |
|---|---|
| Watch (< 2x safety stock) | 24 |
| Below safety stock | 6 |
| No forward demand | 2 |
| Healthy | 1 |

E&O: VR2-CPL, 157 units, obsolete (ECO). Root causes: 6 episodes (2 scrap never posted in ERP, 3 receipts posted late, 1 wrong storage location).

---

## 4. Sensitivity

**Layout**

```
+----------------------------------------------------------------------+
| Title                      [KPI: On-time delivery %]  [Product: All] |
| Base value (BAN) | Tornado: change vs base, low value vs high value  |
|                  |                                                    |
| Safety stock trade-off: OTD vs inventory $ (connected scatter) | Notes |
+----------------------------------------------------------------------+
```

Method in one sentence: every parameter is moved to its low and its high value while all others stay at mid, each setting is run on the same 30 random seeds, and the bar shows the average change against the base case. Details: [`../docs/sensitivity_analysis.md`](../docs/sensitivity_analysis.md).

**Parameters**
- **KPI**: String, List. In the list dialog click **Add values from > Kpi Label**; that adds the six labels exactly as in the data (On-time delivery % / CTB attainment % / Material-gated weeks / Backlog at wk 26, % of demand / Avg HPM inventory, USD m / E&O units at wk 26). Current value: On-time delivery %.
- **Sens Product**: String, list All, GB300, VR. Current value All.

**Data source A:** `sensitivity_summary.csv`

| Name | Formula |
|---|---|
| Show Row | `[Kpi Label] = [KPI] AND [Product] = [Sens Product]` |
| Bar Colour | `IF [Beyond Noise] THEN IIF([Level] = "low", "Low value", "High value") ELSE "Within noise" END` |
| Is Base | `[Param] = "base"` |

1. **Tornado.** Filters: **Show Row** = True, **Is Base** = False. Rows: **Param Label**. Columns: **SUM(Delta Vs Base)**. Mark type: Bar. Colour: **Bar Colour** (Low value = blue `#4E79A7`, High value = orange `#F28E2B`, Within noise = light grey). Sort **Param Label** by Field > **Swing**, Maximum, Descending. Label: **Value Label** (shows the parameter value, e.g. "0.7"). Tooltip: **Value Label**, **Mean**, **Delta Vs Base**, **Delta Se**, **Effect**. Add a reference line at 0.
   - "Low" and "high" are parameter values, not good and bad cases: a low yield is bad, a low lead time is good. That is why colour shows the level and the tooltip shows **Effect** (better / worse).
2. **Base BAN.** Filters: **Show Row** = True, **Is Base** = True. Text: **AVG(Mean)**, with **AVG(P10)** and **AVG(P90)** underneath ("base case, 30 seeds, p10-p90").

**Data source B:** `safety_stock_curve.csv`

3. **Safety stock trade-off.** Filter: **Product** = parameter value (calculated field `[Product] = [Sens Product]`). Columns: **Hpm Inventory Usd M Mean**. Rows: **Otd Pct Mean**. Mark type: Line. Path: **Safety Stock Weeks** (dimension). Label: **Safety Stock Weeks** ("0 wk" ... "6 wk"). Add a second Rows copy as Circle marks (Dual Axis) so each point is visible. Read it as a menu: each step right costs inventory dollars, each step up buys on-time delivery.

**Notes box** (Text object on the dashboard), from the analysis:
- Safety stock is the biggest lever: 1 week instead of 2 costs 36 points of OTD.
- Above 3 weeks, more safety stock buys little OTD (+1 point for about $54m). The rest of the gap is test yield and bonepile time.
- Supplier on-time rate is the most important uncertainty on the material side.
- GB300 volume does not change any ratio: the conclusions do not depend on the volume guess.

**Check your numbers** (KPI = On-time delivery %, Product = All)

| | Value |
|---|---|
| Base case mean (p10-p90) | 65.8% (56.1-73.1) |
| Top bar | Safety stock: 1 wk -36.5, 4 wk +10.5 |
| 2nd | First-pass yield: -16.4 / +13.5 |
| 3rd | Supplier on-time rate: -12.9 / +9.8 |
| Safety stock curve | 2 wk: OTD 65.8%, $120.9m; 3 wk: 75.2%, $166.0m; 4 wk: 76.3%, $220.3m |

---

## 5. Publish and link

1. Put the four dashboards in a **Story** (Story > New Story) or keep them as tabs: File > Save to Tableau Public As... The data is uploaded with the workbook; it is all simulated, so that is fine.
2. On Tableau Public, open the viz > Settings > allow "Show Viz on Profile" and turn on "Allow Access" if you want others to download it.
3. Take a screenshot of each dashboard (1200 x 800), save them as `tableau/img/1_executive_kpis.png` ... `4_sensitivity.png`, and add the Tableau Public link and the screenshots to the main README under "Tableau dashboards".
4. Interview tip: open the Sensitivity page first. It shows you know which assumptions matter, which is the question every simulated project gets.
