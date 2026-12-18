/* Charts for the showcase page. Plain SVG, no libraries. Data: assets/data.js */
(function () {
  "use strict";
  const D = window.SITE_DATA;
  const NS = "http://www.w3.org/2000/svg";
  const PROD = { GB300: "var(--gb300)", VR: "var(--vr)" };
  const PROD_NAME = { GB300: "GB300 NVL72", VR: "Vera Rubin NVL72" };
  const fmt = (v, d = 1) => (v == null || Number.isNaN(v) ? "–" : Number(v).toFixed(d));
  const sign = (v, d = 1) => (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d);

  function el(tag, attrs, parent) {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs) n.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(n);
    return n;
  }
  function text(parent, x, y, str, attrs = {}) {
    const t = el("text", Object.assign({ x, y }, attrs), parent);
    t.textContent = str;
    return t;
  }
  function svg(container, w, h, label) {
    const s = el("svg", { viewBox: `0 0 ${w} ${h}`, role: "img", "aria-label": label });
    container.appendChild(s);
    return s;
  }
  function header(container, title, legend) {
    const t = document.createElement("div");
    t.className = "chart-title";
    t.textContent = title;
    container.appendChild(t);
    if (legend && legend.length) {
      const l = document.createElement("div");
      l.className = "legend";
      legend.forEach(([name, color]) => {
        const s = document.createElement("span");
        const i = document.createElement("i");
        i.style.background = color;
        s.appendChild(i);
        s.appendChild(document.createTextNode(name));
        l.appendChild(s);
      });
      container.appendChild(l);
    }
  }

  // Tooltip -----------------------------------------------------------------
  const tip = document.getElementById("tip");
  function showTip(evt, rows) {
    tip.replaceChildren();
    rows.forEach((r, i) => {
      const line = document.createElement("div");
      if (i === 0) line.style.fontWeight = "600";
      if (r.color) {
        const sw = document.createElement("span");
        sw.className = "sw";
        sw.style.background = r.color;
        line.appendChild(sw);
      }
      line.appendChild(document.createTextNode(r.text));
      tip.appendChild(line);
    });
    tip.hidden = false;
    const pad = 14, rect = tip.getBoundingClientRect();
    let x = evt.clientX + pad, y = evt.clientY + pad;
    if (x + rect.width > window.innerWidth - 8) x = evt.clientX - rect.width - pad;
    if (y + rect.height > window.innerHeight - 8) y = evt.clientY - rect.height - pad;
    tip.style.left = x + "px";
    tip.style.top = y + "px";
  }
  const hideTip = () => { tip.hidden = true; };

  // Table view ----------------------------------------------------------------
  function table(id, cols, rows) {
    const host = document.getElementById(id);
    const t = document.createElement("table");
    const hr = t.createTHead().insertRow();
    cols.forEach((c) => {
      const th = document.createElement("th");
      th.textContent = c.label;
      if (c.num) th.className = "num";
      hr.appendChild(th);
    });
    const tb = t.createTBody();
    rows.forEach((r) => {
      const tr = tb.insertRow();
      cols.forEach((c) => {
        const td = tr.insertCell();
        const v = c.get(r);
        td.textContent = v == null ? "" : v;
        if (c.num) td.className = "num";
      });
    });
    host.appendChild(t);
  }

  // Scales --------------------------------------------------------------------
  const lin = (d0, d1, r0, r1) => (v) => r0 + ((v - d0) / (d1 - d0)) * (r1 - r0);
  function yGrid(g, y, ticks, x0, x1, suffix = "") {
    const grid = el("g", { class: "grid" }, g);
    ticks.forEach((t) => {
      el("line", { x1: x0, x2: x1, y1: y(t), y2: y(t) }, grid);
      text(g, x0 - 8, y(t) + 4, t + suffix, { "text-anchor": "end" });
    });
  }

  // Hero tiles ------------------------------------------------------------------
  (function tiles() {
    const tot = Object.fromEntries(D.totals.map((r) => [r.product_id, r]));
    const ss = Object.fromEntries(D.safety_stock.map((d) => [d.safety_stock_weeks, d]));
    const ssLow = D.tornado.find((r) => r.param === "safety_stock" && r.level === "low");
    const items = [
      [fmt(100 * tot.VR.racks_built / tot.VR.build_target, 0) + "%", "of planned Vera Rubin racks got built. The new-product ramp is the bottleneck."],
      [sign(ssLow.delta_vs_base) + " pts", "on-time delivery if safety stock drops from 2 weeks to 1. The biggest lever."],
      ["3 weeks", "is the safety-stock sweet spot: " + sign(ss[3].otd_pct_mean - ss[2].otd_pct_mean) + " pts on-time; a 4th week adds only " + sign(ss[4].otd_pct_mean - ss[3].otd_pct_mean) + "."],
    ];
    const host = document.getElementById("tiles");
    items.forEach(([v, l]) => {
      const d = document.createElement("div");
      d.className = "tile";
      const a = document.createElement("div"); a.className = "v"; a.textContent = v;
      const b = document.createElement("div"); b.className = "l"; b.textContent = l;
      d.append(a, b);
      host.appendChild(d);
    });
    document.getElementById("base-otd").textContent = fmt(D.base_otd);
    document.getElementById("n-seeds").textContent = D.n_seeds;
  })();

  // 1. Racks planned vs built by week, one panel per product (own y-scale) ----
  (function ctb() {
    const host = document.getElementById("chart-ctb");
    header(host, "Racks per week: planned vs built", [["Build target (planned)", "var(--target)"], ["GB300 built", PROD.GB300], ["Vera Rubin built", PROD.VR]]);
    const weeks = [...new Set(D.weekly.map((r) => r.week_no))];
    ["GB300", "VR"].forEach((p) => {
      const rows = D.weekly.filter((r) => r.product_id === p);
      const W = 900, H = 230, m = { l: 44, r: 16, t: 26, b: 30 };
      const s = svg(host, W, H, PROD_NAME[p] + ": racks planned vs built per week");
      text(s, m.l, 14, PROD_NAME[p], { class: "lbl", "font-weight": 600 });
      const maxV = Math.max(...rows.map((r) => r.build_target));
      const top = Math.ceil(maxV / 10) * 10, tick = top <= 20 ? 5 : 10;
      const y = lin(0, top, H - m.b, m.t);
      const ticks = []; for (let t = 0; t <= top; t += tick) ticks.push(t);
      yGrid(s, y, ticks, m.l, W - m.r);
      const band = (W - m.l - m.r) / weeks.length, bw = Math.min(band * 0.7, 26);
      const xc = (w) => m.l + band * (w - 0.5);
      weeks.forEach((w) => { if (w === 1 || w % 5 === 0) text(s, xc(w), H - m.b + 18, "Wk " + w, { "text-anchor": "middle" }); });
      rows.forEach((r) => {
        const cx = xc(r.week_no);
        if (r.build_target > 0) el("rect", { x: cx - bw / 2, y: y(r.build_target), width: bw, height: y(0) - y(r.build_target), rx: 3, fill: "var(--target)" }, s);
        if (r.racks_built > 0) el("rect", { x: cx - bw / 2 + 4, y: y(r.racks_built), width: bw - 8, height: y(0) - y(r.racks_built), rx: 2, fill: PROD[p] }, s);
        const hit = el("rect", { x: cx - band / 2, y: m.t, width: band, height: H - m.t - m.b, fill: "transparent" }, s);
        hit.addEventListener("mousemove", (e) => {
          const out = [{ text: `${PROD_NAME[p]}, week ${r.week_no} (${r.week_start})` }];
          if (!r.build_target) out.push({ text: "No build planned" });
          else {
            out.push({ color: PROD[p], text: `Built ${r.racks_built} of ${r.build_target} planned` });
            out.push({ text: `Material supported ${r.ctb_racks} racks (CTB ${fmt(r.ctb_attainment_pct, 0)}%)` });
            if (r.gating_part_description) out.push({ text: "Gated by " + r.gating_part_description });
          }
          showTip(e, out);
        });
        hit.addEventListener("mouseleave", hideTip);
      });
    });
    const tot = Object.fromEntries(D.totals.map((r) => [r.product_id, r]));
    const take = document.getElementById("ctb-take");
    [
      [`${tot.GB300.racks_built} / ${tot.GB300.build_target}`, "GB300 built vs planned. Mature line, gated " + tot.GB300.gated_weeks + " of 26 weeks."],
      [`${tot.VR.racks_built} / ${tot.VR.build_target}`, "Vera Rubin built vs planned. Gated " + tot.VR.gated_weeks + " weeks, mostly cooling and power parts."],
      [`${tot.VR.racks_shipped} / ${tot.VR.racks_due}`, "Vera Rubin shipped vs due. The ramp drives delivery risk."],
    ].forEach(([b, t]) => {
      const d = document.createElement("div");
      const bb = document.createElement("b"); bb.textContent = b;
      d.append(bb, document.createTextNode(t));
      take.appendChild(d);
    });

    table("table-ctb", [
      { label: "Week", get: (r) => r.week_no, num: true },
      { label: "Product", get: (r) => r.product_id },
      { label: "Build target", get: (r) => r.build_target, num: true },
      { label: "Clear to build", get: (r) => r.ctb_racks, num: true },
      { label: "Built", get: (r) => r.racks_built, num: true },
      { label: "CTB %", get: (r) => fmt(r.ctb_attainment_pct), num: true },
      { label: "Gating part", get: (r) => r.gating_part_description },
    ], D.weekly);
  })();

  // 2. Tornado: change in OTD by parameter ----------------------------------
  // Display names with the base (mid) value, and short labels for each level.
  const PARAM_SHOW = {
    safety_stock: { name: "Safety stock", base: "2 wk", low: "1 wk", high: "4 wk" },
    first_pass_yield: { name: "Test yield, GB300/VR", base: "92/82%", low: "85/70%", high: "97/92%" },
    supplier_otd: { name: "Supplier on-time rate", base: "85%", low: "70%", high: "95%" },
    repair_weeks: { name: "Bonepile repair time", base: "2 wk", low: "1 wk", high: "4 wk" },
    repair_success: { name: "Repair success rate", base: "85%", low: "70%", high: "95%" },
    vr_peak_ratio: { name: "VR volume vs GB300", base: "0.5x", low: "0.25x", high: "1x" },
    capacity: { name: "Line capacity", base: "1.1x", low: "unlimited", high: "1.0x" },
  };
  const NOISE_SHORT = {
    forecast_volatility: "forecast error", lead_time_no_evidence: "lead times", lead_time_evidence: "cooling-part lead times",
    gb300_volume: "volume", eco_count: "ECOs", nvidia_allocation: "NVIDIA allocation",
  };
  const byParam = {};
  D.tornado.forEach((r) => { (byParam[r.param] = byParam[r.param] || {})[r.level] = r; });
  const params = Object.keys(byParam).sort((a, b) => byParam[a].low.swing_rank - byParam[b].low.swing_rank);
  const real = params.filter((p) => byParam[p].low.beyond_noise || byParam[p].high.beyond_noise);
  const noise = params.filter((p) => !real.includes(p));

  (function tornado() {
    const host = document.getElementById("chart-tornado");
    header(host, "Change in on-time delivery when one assumption moves (base case = " + fmt(D.base_otd) + "%)", [["Real effect", "var(--bar)"], ["Within noise", "var(--noise)"]]);
    const rowH = 44, m = { l: 250, r: 110, t: 8, b: 48 };
    const rows = real.length + 1;
    const W = 900, H = m.t + m.b + rows * rowH;
    const s = svg(host, W, H, "Change in on-time delivery for each assumption at its low and high value");
    const x = lin(-48, 16, m.l, W - m.r);
    const grid = el("g", { class: "grid" }, s);
    [-40, -30, -20, -10, 0, 10].forEach((t) => {
      el("line", { x1: x(t), x2: x(t), y1: m.t, y2: m.t + real.length * rowH }, grid);
      text(s, x(t), H - m.b + 18, (t > 0 ? "+" : "") + t, { "text-anchor": "middle" });
    });
    text(s, x(-16), H - 8, "Change in on-time delivery, percentage points (left = worse, right = better)", { "text-anchor": "middle" });
    el("line", { x1: x(0), x2: x(0), y1: m.t, y2: m.t + real.length * rowH, class: "axis", "stroke-width": 1.5 }, s);
    real.forEach((p, i) => {
      const y0 = m.t + i * rowH, show = PARAM_SHOW[p] || { name: byParam[p].low.param_label, base: "", low: byParam[p].low.value_label, high: byParam[p].high.value_label };
      const lbl = text(s, m.l - 12, y0 + rowH / 2 - 2, (i < 3 ? "#" + (i + 1) + " " : "") + show.name, { "text-anchor": "end", class: "lbl" });
      if (i < 3) lbl.setAttribute("font-weight", 700);
      text(s, m.l - 12, y0 + rowH / 2 + 13, "base " + show.base, { "text-anchor": "end", "font-size": 11 });
      ["low", "high"].forEach((lv, j) => {
        const r = byParam[p][lv];
        const by = y0 + 7 + j * 16, bh = 13, v = r.delta_vs_base;
        const x0 = Math.min(x(0), x(v)), w = Math.max(Math.abs(x(v) - x(0)), 1.5);
        el("rect", { x: x0, y: by, width: w, height: bh, rx: 3, fill: r.beyond_noise ? "var(--bar)" : "var(--noise)" }, s);
        const tx = v >= 0 ? x(v) + 6 : x(v) - 6;
        text(s, tx, by + 10, show[lv] + ": " + (r.beyond_noise ? sign(v) : "noise"), { "text-anchor": v >= 0 ? "start" : "end", class: "lbl", "font-size": 11 });
        const hit = el("rect", { x: m.l, y: by - 1, width: W - m.l - m.r, height: bh + 2, fill: "transparent" }, s);
        hit.addEventListener("mousemove", (e) => showTip(e, [
          { text: show.name + " = " + show[lv] + " (base " + show.base + ")" },
          { text: `On-time delivery ${sign(v)} pts` },
          { text: r.beyond_noise ? "Real effect (beyond 2 standard errors)" : `Within noise (2 SE = ${fmt(2 * r.delta_se)} pts)` },
        ]));
        hit.addEventListener("mouseleave", hideTip);
      });
    });
    const yN = m.t + real.length * rowH + rowH / 2;
    text(s, m.l - 12, yN + 4, noise.length + " other assumptions", { "text-anchor": "end", class: "lbl" });
    text(s, m.l + 4, yN + 4, "No measurable effect: " + noise.map((p) => NOISE_SHORT[p] || p).join(", "), { "font-size": 12 });

    // Top-3 cards, built from the same rows the chart shows
    const NOTE = {
      safety_stock: "A planner decision, not an uncertainty.",
      first_pass_yield: "A testing problem, not a parts problem.",
      supplier_otd: "Lead-time length itself had no effect.",
    };
    const cards = document.getElementById("tornado-cards");
    real.slice(0, 3).forEach((p, i) => {
      const show = PARAM_SHOW[p], lo = byParam[p].low, hi = byParam[p].high;
      const c = document.createElement("div"); c.className = "card";
      const h = document.createElement("h3"); h.textContent = "#" + (i + 1) + " " + show.name;
      const t = document.createElement("p");
      t.textContent = `${show.low}: ${sign(lo.delta_vs_base)} pts · ${show.high}: ${sign(hi.delta_vs_base)} pts (base ${show.base}). ${NOTE[p] || ""}`;
      c.append(h, t); cards.appendChild(c);
    });

    table("table-tornado", [
      { label: "Parameter", get: (r) => r.param_label },
      { label: "Type", get: (r) => r.param_type },
      { label: "Level", get: (r) => r.level },
      { label: "Value", get: (r) => r.value_label },
      { label: "Δ OTD (pts)", get: (r) => sign(r.delta_vs_base), num: true },
      { label: "2 SE", get: (r) => fmt(2 * r.delta_se), num: true },
      { label: "Effect", get: (r) => (r.beyond_noise ? "real" : "within noise") },
    ], D.tornado.slice().sort((a, b) => a.swing_rank - b.swing_rank));
  })();

  // 3. Safety stock curves (two charts, one axis each) ------------------------
  (function ssTradeoff() {
    const host = document.getElementById("chart-ss");
    header(host, "What each extra week of safety stock costs, and what it buys");
    const rows = D.safety_stock;
    const W = 900, H = 400, m = { l: 56, r: 30, t: 16, b: 50 };
    const s = svg(host, W, H, "On-time delivery against processor-board inventory for 0 to 6 weeks of safety stock");
    const x = lin(80, 350, m.l, W - m.r);
    const y = lin(0, 100, H - m.b, m.t);
    yGrid(s, y, [0, 25, 50, 75, 100], m.l, W - m.r, "%");
    [100, 150, 200, 250, 300, 350].forEach((t) => text(s, x(t), H - m.b + 18, "$" + t + "m", { "text-anchor": "middle" }));
    text(s, (m.l + W - m.r) / 2, H - 6, "Average inventory of processor boards (the priciest part), USD millions", { "text-anchor": "middle" });
    const t = el("text", { x: 14, y: (m.t + H - m.b) / 2, "text-anchor": "middle", transform: `rotate(-90 14 ${(m.t + H - m.b) / 2})` }, s);
    t.textContent = "On-time delivery %";
    const px = (r) => x(r.hpm_inventory_usd_m_mean), py = (r) => y(r.otd_pct_mean);
    el("path", { d: rows.map((r, i) => (i ? "L" : "M") + px(r) + "," + py(r)).join(""), fill: "none", stroke: "var(--gb300)", "stroke-width": 2 }, s);
    const r2 = rows[2], r3 = rows[3], r4 = rows[4];
    // annotations for the two key steps
    text(s, (px(r2) + px(r3)) / 2 + 6, (py(r2) + py(r3)) / 2 + 26, `2→3 wk: ${sign(r3.otd_pct_mean - r2.otd_pct_mean)} pts for $${fmt(r3.hpm_inventory_usd_m_mean - r2.hpm_inventory_usd_m_mean, 0)}m`, { class: "lbl", "font-size": 12, "font-weight": 600 });
    text(s, px(r4), py(r4) - 18, `3→4 wk: ${sign(r4.otd_pct_mean - r3.otd_pct_mean)} pts for $${fmt(r4.hpm_inventory_usd_m_mean - r3.hpm_inventory_usd_m_mean, 0)}m`, { class: "lbl", "font-size": 12, "font-weight": 600 });
    rows.forEach((r) => {
      const wk = r.safety_stock_weeks, key = wk === 2 || wk === 3;
      el("circle", { cx: px(r), cy: py(r), r: key ? 7 : 5, fill: wk === 3 ? "var(--vr)" : "var(--gb300)", stroke: "var(--surface-1)", "stroke-width": 2 }, s);
      const lab = wk + " wk" + (wk === 2 ? " (base)" : wk === 3 ? " (sweet spot)" : "");
      const pos = wk <= 1 ? [10, 4, "start"] : wk === 2 ? [-12, 4, "end"] : wk === 3 ? [-10, -12, "end"] : [0, 22, "middle"];
      text(s, px(r) + pos[0], py(r) + pos[1], lab, { "text-anchor": pos[2], class: "lbl", "font-size": 12, "font-weight": key ? 700 : 400 });
      const hit = el("circle", { cx: px(r), cy: py(r), r: 18, fill: "transparent" }, s);
      hit.addEventListener("mousemove", (e) => showTip(e, [
        { text: wk + " weeks of safety stock" },
        { text: `On-time delivery ${fmt(r.otd_pct_mean)}% (p10–p90 ${fmt(r.otd_pct_p10)}–${fmt(r.otd_pct_p90)})` },
        { text: `Processor-board inventory $${fmt(r.hpm_inventory_usd_m_mean)}m` },
        { text: `CTB attainment ${fmt(r.ctb_attainment_pct_mean)}%` },
      ]));
      hit.addEventListener("mouseleave", hideTip);
    });
  })();
  (function ssTake() {
    const r = Object.fromEntries(D.safety_stock.map((d) => [d.safety_stock_weeks, d]));
    const take = document.getElementById("ss-take");
    [
      [sign(r[3].otd_pct_mean - r[2].otd_pct_mean) + " pts OTD", `2 → 3 weeks, for about $${fmt(r[3].hpm_inventory_usd_m_mean - r[2].hpm_inventory_usd_m_mean, 0)}m more inventory. Worth it.`],
      [sign(r[4].otd_pct_mean - r[3].otd_pct_mean) + " pts OTD", `3 → 4 weeks, for another $${fmt(r[4].hpm_inventory_usd_m_mean - r[3].hpm_inventory_usd_m_mean, 0)}m. Diminishing returns.`],
      ["~" + fmt(100 - r[6].otd_pct_mean, 0) + " pts gap", "left at 6 weeks: test failures, not material."],
    ].forEach(([b, t]) => {
      const d = document.createElement("div");
      const bb = document.createElement("b"); bb.textContent = b;
      d.append(bb, document.createTextNode(t));
      take.appendChild(d);
    });
    table("table-ss", [
      { label: "Safety stock (wk)", get: (d) => d.safety_stock_weeks, num: true },
      { label: "OTD % mean", get: (d) => fmt(d.otd_pct_mean), num: true },
      { label: "OTD p10", get: (d) => fmt(d.otd_pct_p10), num: true },
      { label: "OTD p90", get: (d) => fmt(d.otd_pct_p90), num: true },
      { label: "CTB % mean", get: (d) => fmt(d.ctb_attainment_pct_mean), num: true },
      { label: "Inventory USD m", get: (d) => fmt(d.hpm_inventory_usd_m_mean), num: true },
    ], D.safety_stock);
  })();

  // 4. Supplier dumbbell ------------------------------------------------------
  (function supplier() {
    const host = document.getElementById("chart-supplier");
    header(host, "Supplier on-time delivery %", [["By PO line", "var(--line)"], ["By quantity", "var(--qty)"]]);
    const rows = D.supplier.slice().sort((a, b) => a.otd_line_pct - b.otd_line_pct);
    const rowH = 34, m = { l: 300, r: 30, t: 8, b: 30 }, W = 900, H = m.t + m.b + rows.length * rowH;
    const s = svg(host, W, H, "Dot plot of supplier on-time delivery by PO line and by quantity");
    const x = lin(0, 100, m.l, W - m.r);
    const grid = el("g", { class: "grid" }, s);
    [0, 25, 50, 75, 100].forEach((t) => {
      el("line", { x1: x(t), x2: x(t), y1: m.t, y2: H - m.b }, grid);
      text(s, x(t), H - m.b + 18, t + "%", { "text-anchor": "middle" });
    });
    rows.forEach((r, i) => {
      const cy = m.t + i * rowH + rowH / 2;
      const name = r.supplier_name.replace(" (supplier of NVIDIA-supplied material)", " (allocated material)");
      text(s, m.l - 12, cy + 4, name, { "text-anchor": "end", class: "lbl" });
      el("line", { x1: x(r.otd_line_pct), x2: x(r.otd_qty_pct), y1: cy, y2: cy, stroke: "var(--axis)", "stroke-width": 2 }, s);
      el("circle", { cx: x(r.otd_line_pct), cy, r: 6, fill: "var(--line)", stroke: "var(--surface-1)", "stroke-width": 2 }, s);
      el("circle", { cx: x(r.otd_qty_pct), cy, r: 6, fill: "var(--qty)", stroke: "var(--surface-1)", "stroke-width": 2 }, s);
      const hit = el("rect", { x: m.l, y: cy - rowH / 2, width: W - m.l - m.r, height: rowH, fill: "transparent" }, s);
      hit.addEventListener("mousemove", (e) => showTip(e, [
        { text: r.supplier_name },
        { color: "var(--line)", text: `By PO line: ${fmt(r.otd_line_pct)}% of ${r.po_lines} lines` },
        { color: "var(--qty)", text: `By quantity: ${fmt(r.otd_qty_pct)}%` },
        { text: `When late: ${fmt(r.avg_weeks_late_when_late, 2)} weeks on average` },
      ]));
      hit.addEventListener("mouseleave", hideTip);
    });
    table("table-supplier", [
      { label: "Supplier", get: (r) => r.supplier_name },
      { label: "PO lines", get: (r) => r.po_lines, num: true },
      { label: "OTD by line %", get: (r) => fmt(r.otd_line_pct), num: true },
      { label: "OTD by qty %", get: (r) => fmt(r.otd_qty_pct), num: true },
      { label: "Avg weeks late", get: (r) => fmt(r.avg_weeks_late_when_late, 2), num: true },
    ], D.supplier);
  })();

  // 5. ERP vs MES table -------------------------------------------------------
  table("table-recon", [
    { label: "Part", get: (r) => r.part_id },
    { label: "Weeks", get: (r) => r.from_week + "–" + r.to_week },
    { label: "Duration (wk)", get: (r) => r.n_weeks, num: true },
    { label: "ERP − MES units", get: (r) => r.diff_units, num: true },
    { label: "Likely root cause", get: (r) => r.likely_root_cause },
  ], D.erp_mes);
})();
