# Sensitivity analysis (week 3)

**Question:** most operating parameters in this model have no public evidence and run as low / mid / high scenarios (see [`assumptions.md`](assumptions.md)). Which of those guesses actually change the answer, and which ones can a planner ignore?

**Method: one at a time (OAT).** The base case sets every parameter to `mid`. Each parameter is then moved to its `low` and to its `high` value while all others stay at `mid`. 13 parameters x 2 levels + base = 27 settings.

- **30 random seeds per setting, the same 30 for every setting** (common random numbers). The effect of a parameter is the average of the paired difference *setting minus base on the same seed*, so random noise mostly cancels.
- **"Within noise"** means the average paired difference is smaller than 2 standard errors. Those effects are not reported as findings.
- **KPIs use the same definitions as the SQL queries.** `tests/validate_tableau_data.py` recomputes every KPI from PostgreSQL for the published mid run and checks they match the Python numbers exactly.
- Code: `src/sensitivity.py`. Output: `tableau/data/sensitivity_summary.csv`, `sensitivity_runs.csv`, `safety_stock_curve.csv`.

| KPI (weeks 1-26, both products) | Definition | Source query |
|---|---|---|
| On-time delivery % | Racks due in the window that shipped by their due week (FIFO) | Q8 |
| CTB attainment % | sum min(clear-to-build, build target) / sum build target | Q8 |
| Material-gated weeks | Product-weeks where clear-to-build < build target (out of 52) | Q1 |
| Backlog at week 26 | Open racks at week 26 / racks due in weeks 1-26 | Q8 |
| Avg HPM inventory, USD m | Average on-hand value of host processor boards, the only parts with a public cost (E1-E3) | MES snapshot |
| E&O units at week 26 | Excess + obsolete units | Q5 |

## Base case

| KPI | Mean of 30 seeds | p10 - p90 | Published run (seed 42) |
|---|---|---|---|
| On-time delivery % | 65.8 | 56.1 - 73.1 | 70.4 |
| CTB attainment % | 84.0 | 76.9 - 89.5 | 82.3 |
| Material-gated weeks (of 52) | 23.8 | 19.9 - 29.0 | 21 |
| Backlog at week 26, % of demand | 3.3 | 1.5 - 5.1 | 5.0 |
| Avg HPM inventory, USD m | 120.9 | 110.0 - 129.2 | 123.0 |
| E&O units at week 26 | 145 | 87 - 215 | 157 |

The run used in the Excel workbook and the dashboards (seed 42) is inside the p10-p90 band on every KPI. Its on-time delivery is a little better than the average seed.

## What moves on-time delivery (change vs base, percentage points)

| Parameter | Low value -> effect | High value -> effect | Type |
|---|---|---|---|
| Safety stock (weeks) | 1 wk -> **-36.5** | 4 wk -> **+10.5** | decision |
| First-pass test yield (GB300 / VR) | 0.85 / 0.70 -> **-16.4** | 0.97 / 0.92 -> **+13.5** | scenario |
| Supplier on-time rate | 0.70 -> **-12.9** | 0.95 -> **+9.8** | scenario |
| Bonepile repair time (weeks) | 1 wk -> **+7.3** | 4 wk -> **-13.0** | scenario |
| Bonepile repair success rate | 0.70 -> -4.4 | 0.95 -> +3.7 | scenario |
| VR peak volume vs GB300 | 0.25 -> within noise | 1.0 -> -4.9 | scenario |
| Line capacity multiplier | unconstrained -> +1.1 | 1.00 -> -1.1 | scenario |
| Forecast volatility, both lead-time parameters, GB300 volume, ECO count, NVIDIA allocation | all within noise | all within noise | |

## Findings

1. **Safety stock is the biggest lever, and it is a decision, not an uncertainty.** Cutting it from 2 to 1 week costs 36 points of on-time delivery, more than any uncertain parameter. Going from 2 to 4 weeks adds 10 points.
2. **The value of extra safety stock flattens after 3 weeks.** Safety stock from 0 to 6 weeks, everything else at mid (`safety_stock_curve.csv`):

   | Safety stock | OTD % | CTB attainment % | Avg HPM inventory, USD m |
   |---|---|---|---|
   | 1 wk | 29.3 | 62.3 | 100.5 |
   | 2 wk (base) | 65.8 | 84.0 | 120.9 |
   | 3 wk | 75.2 | 92.0 | 166.0 |
   | 4 wk | 76.3 | 94.3 | 220.3 |
   | 6 wk | 77.8 | 96.7 | 329.1 |

   Going from 2 to 3 weeks buys 9.4 points of OTD for about $45m more processor-board inventory. The fourth week buys 1.1 points for another $54m. Above 3 weeks the remaining OTD gap comes from test failures and bonepile time, which more material cannot fix.
3. **Test yield and bonepile repair time move OTD but barely move CTB.** They act after the rack is built, so they are a test-and-repair problem, not a material problem. A material planner who reports only CTB would miss them.
4. **Supplier on-time rate is the most important uncertainty on the material side.** It is the only external parameter that moves CTB attainment, gated weeks, OTD and inventory together. A one-week supplier slip is what turns into a shortage, because MRP orders exactly against the promised date.
5. **Lead time length hardly matters, lateness does.** Moving all evidence-free lead times from 8 to 16 weeks, or CDU / manifold / cold plate across their published ranges, stays within noise for OTD. In this model the planner knows the lead time and orders early enough; what hurts is a supplier missing the promised week. Lead-time *variability* beyond the late-delivery rule is not modelled, so this finding is limited to that assumption.
6. **Scale does not change the ratios.** GB300 volume from 10 to 40 racks a week is within noise for OTD, CTB and backlog. This confirms the README claim that conclusions do not depend on the volume guess. Volume does scale dollars and units (inventory, E&O).
7. **E&O is driven by engineering changes.** With no ECO there is no E&O at all (lot-for-lot ordering). The second ECO adds 186 units. Longer evidenced lead times add 72 units, because more rev-A stock is already on order when the change is announced.
8. **NVIDIA allocation has no measurable effect in this model.** A partial allocation only slips the rest by one week, and safety stock absorbs that. This is a property of the model's allocation rule, not evidence that allocation risk is small in reality.

## Limits

- One-at-a-time analysis does not show interactions. For example, low yield and long repair time together are probably worse than the sum of the two effects.
- The low / mid / high values are scenario guesses (see `config/parameters.yaml`). The analysis ranks which guesses matter; it does not make any of them more accurate.
- HPM inventory is in dollars only because the processor board is the only part with a public cost estimate. Other parts are not costed.
- All the [known limitations](assumptions.md) of the simulation apply (no MOQ, single sourcing, single site, weekly buckets).
