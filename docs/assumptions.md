# Assumption Register

**Rule: every assumption needs evidence. Anything without evidence is either left out or run as a labelled scenario parameter (low / mid / high), never presented as a real number.**

Credibility: **High** = official documentation, company executives on record, or the job postings themselves. **Medium** = mainstream media relaying analyst reports. **Low** = blogs, social posts, unattributed notes (reference only, never used in the model).

All IDs (B1, C1, D, E1 ...) are referenced from `config/parameters.yaml` and `config/parts.csv`.

---

## A. Target role profile (AI server manufacturing)

Built from typical public job postings for AI-server manufacturing roles; no single employer is modelled.

| Role | What the project has to show |
|---|---|
| Data Analyst | Tableau dashboards for factory management (60% of the role), SQL, Python, PostgreSQL, Excel; plus: electronics manufacturing, Git |
| Material Planner | Product lines incl. **VR systems and GB300 racks**; weekly CTB report, shortage recovery, forecast waterfall, E&O, inventory health |
| Global Service Project Coordinator | Daily trackers and KPI dashboards; data discrepancy investigation; SAP storage locations, MES clean-up, bonepile disposition |

"VR = Vera Rubin" is an inference from context; the postings do not spell it out.

## B. Reference plant (public information)

The simulated plant, **Ridgeline Compute Systems**, is fictional (see the README). Only industry-level public facts were used to decide that a U.S. rack plant would build GB300 and Vera Rubin in parallel.

| # | Fact | Cred. | Source |
|---|---|---|---|
| B1 | NVIDIA: U.S. partner factories manufacture NVIDIA AI systems, **including GB300 tray modules** | High | [NVIDIA blog](https://blogs.nvidia.com/blog/nvidia-and-partners-build-in-america-for-america/) |
| B2 | Material Planner postings in AI-server manufacturing list VR systems and GB300 racks | High | Job postings |

Plant volumes and rack-vs-tray mix: **no public data.**

## C. Product timeline (NVIDIA)

| # | Fact | Cred. | Source |
|---|---|---|---|
| C1 | NVIDIA CFO (Q1 FY2027 call, 2026-05-20): Vera Rubin production shipments start in Q3, ramp continues into Q4; demand for GB300 NVL72 "particularly strong"; Blackwell and Rubin revenue foreseen through calendar 2027 | High | [NVIDIA earnings call transcript](https://s201.q4cdn.com/141608511/files/doc_financials/2027/q1/NVDA-Q1-2027-Earnings-Call-20-May-2026-5_00-PM-ET.pdf) |
| C2 | NVIDIA (2026-05-31): Vera Rubin ramping into full production; system builders in full-scale production; production shipments begin "this fall" | High | [NVIDIA newsroom](https://nvidianews.nvidia.com/news/vera-rubin-full-production-agentic-ai-factory) |

**GB300 and VR run in parallel. No GB300 ramp-down is assumed.**

## D. Rack structure (BOM basis)

| Item | GB300 NVL72 | Vera Rubin NVL72 |
|---|---|---|
| Compute trays | 18 (2 Grace + 4 B300 each) | 18 (2 Vera + 4 Rubin, on 2 HPMs) |
| Switch trays | 9 (2 NVSwitch ASICs each) | 9 (4 NVLink 6 Switch ASICs each) |
| Power | 8 shelves x 33 kW, 6 x 5.5 kW PSU each | 4 shelves x 110 kW, 6 x 18.3 kW PSU each |
| Mgmt switches | 2 x SN2201 | 2 x SN2201 (same model MSN2201-CSMRC) |
| In-tray networking | 2 CX-8 mezzanine boards + 1 BlueField-3 | 4 CX-9 modules (8 SuperNICs) + 1 BlueField-4 |
| In-tray storage | 1 M.2 boot + 4 E1.S | 1 E1.S boot + 4 E1.S (Gen6) |
| NVLink backplane | 4 cable cartridges (supplied by NVIDIA) | 4 cable cartridges (supplied by NVIDIA) |
| Cooling | Liquid; 1 CDU, 2 manifolds | Liquid; 1 CDU, 2 manifolds |
| Busbar | 1 x 1,400 A | 1 x 5,000 A |

Sources (High): [NVIDIA GB300 RA](https://docs.nvidia.com/reference-architectures/nvl72-ai-factory/components.md), [Lenovo LP2357](https://lenovopress.lenovo.com/lp2357-lenovo-nvidia-gb300-nvl72-rack-scale-ai), [NVIDIA VR RA](https://docs.nvidia.com/reference-architectures/vera-rubin-nvl72-ai-factory/system-hardware), [Lenovo LP2527](https://lenovopress.lenovo.com/lp2527-lenovo-nvidia-vera-rubin-nvl72), [NVIDIA VR overview](https://docs.nvidia.com/dccpu/vera-mn-perf-tuning-guide/overview.html)

## E. Cost

| # | Value | Cred. | Source |
|---|---|---|---|
| E1 | ODM purchase price: GB300 rack ~$3.99M, VR200 ~$7.8M (Morgan Stanley estimate) | Medium | [Longbridge](https://longbridge.com/en/news/287728024) |
| E2 | Memory content: GB300 $373,939; VR200 $2,001,600 | Medium | Same |
| E3 | GPU share of rack cost: GB300 ~63%, VR200 ~51% | Medium | [Locsic](https://locsic.com/thinking/morgan-stanley-rubin-bom-teardown/) |
| E4 | GB300 in-rack liquid cooling content ~$49,860 | Medium | [gpusmith](https://gpusmith.com/articles/en/gb300-nvl72-cost-per-rack-per-gpu) |
| E5 | Wolfe Research: NVIDIA boards ~75% of rack price | Medium | Same |

HPM unit cost used in the model = E1 x E3 / 36 (GPU portion only; excludes CPU). All other unit costs: **not available -> left blank.**

## F. Lead times (market-wide, not any one company's terms)

| # | Part | Lead time | Cred. | Source |
|---|---|---|---|---|
| F1 | Power management ICs, BMCs | 21-26 weeks (TrendForce, Apr 2026) | Med-High | [The Register](https://assets.theregister.com/2026/04/23/ai_now_gobbling_up_power/) |
| F2 | Quick disconnects, manifolds | 18-24 weeks (Jul 2026) | Medium | [Savrn](https://savrn.com/research/data-center-supply-chain-crisis) |
| F3 | CDUs | 20-26 weeks (early 2026) | Med-Low | [EnkiAI](https://enkiai.com/data-center/vertiv-liquid-cooling-microsoft/) |
| F4 | Cold plates (custom tooling) | 14-20 weeks | Med-Low | [IndexBox](https://www.indexbox.io/store/asia-ai-server-chassis-market-analysis-forecast-size-trends-and-insights/) |
| F6 | B300/GB300 GPUs: lead times significantly longer (no figure) | Medium | Commercial Times via Substack |

F1 covers chips, not finished PSUs, so it is **not** applied to power shelves.

## G. NVIDIA-supplied / specified material

| # | Fact | Cred. | Source |
|---|---|---|---|
| G1 | Cable cartridges supplied by NVIDIA | High | Lenovo product guides |
| G2 | Ming-Chi Kuo: "customisation not allowed" parts are 20-22% of the VR200 compute tray vs 5-7% for GB300 | Medium | Analyst industry survey |

## H. No public evidence -> scenario parameters

Plant weekly demand/capacity, forecast volatility, rack test yield (B5 is a single task, not rack yield), most unit costs, supplier on-time rates, shared part numbers beyond SN2201.

## J-L. How every parameter is handled

See `config/parameters.yaml`. Each parameter is typed **fact / evidence_range / scenario / decision / method** and points back to the IDs above.

**Simplifications (stated up front, with their effect):**

| Not modelled | Why | Effect |
|---|---|---|
| MOQ / lot sizes | No data | Lot-for-lot ordering -> **E&O is understated** |
| Transit, tariffs | No data | Folded into lead time |
| Multi-site network | No data | Single site |
| Holidays, shifts | Unknown schedule | Weekly buckets, constant capacity |
| Assembly scrap | No data | Folded into test yield |
| Service spares | No data | Not modelled |
| Full costing | Most unit costs unknown | $ only where evidence exists |
| Dual sourcing | No data | Every part single-source -> shortage risk is **overstated** |

**Note on low / mid / high:** they are parameter *values*, not optimistic / pessimistic cases (a low yield is pessimistic, a low lead time is optimistic). Sensitivity is analysed one parameter at a time (30 seeds per setting, common random numbers); see [`sensitivity_analysis.md`](sensitivity_analysis.md) for which parameters change the results and which stay within noise.
