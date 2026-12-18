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
  (function tornado() {
    const host = document.getElementById("chart-tornado");
    header(host, "Change in on-time delivery vs base case, percentage points", [["Real effect", "var(--bar)"], ["Within noise", "var(--noise)"]]);
    const params = [...new Map(D.tornado.map((r) => [r.param, r])).values()].sort((a, b) => a.swing_rank - b.swing_rank);
    const rowH = 38, m = { l: 290, r: 90, t: 8, b: 30 };
    const W = 900, H = m.t + m.b + params.length * rowH;
    const s = svg(host, W, H, "Tornado chart of the change in on-time delivery for each parameter at its low and high value");
    const x = lin(-40, 15, m.l, W - m.r);
    const grid = el("g", { class: "grid" }, s);
    [-40, -30, -20, -10, 0, 10].forEach((t) => {
      el("line", { x1: x(t), x2: x(t), y1: m.t, y2: H - m.b }, grid);
      text(s, x(t), H - m.b + 18, (t > 0 ? "+" : "") + t, { "text-anchor": "middle" });
    });
    el("line", { x1: x(0), x2: x(0), y1: m.t, y2: H - m.b, class: "axis", "stroke-width": 1.5 }, s);
    params.forEach((p, i) => {
      const y0 = m.t + i * rowH;
      const lbl = text(s, m.l - 12, y0 + rowH / 2 + 4, p.param_label, { "text-anchor": "end", class: "lbl" });
      if (p.param_type === "decision") lbl.setAttribute("font-weight", 700);
      ["low", "high"].forEach((lv, j) => {
        const r = D.tornado.find((d) => d.param === p.param && d.level === lv);
        const by = y0 + 5 + j * 14, bh = 12, v = r.delta_vs_base;
        const x0 = Math.min(x(0), x(v)), w = Math.max(Math.abs(x(v) - x(0)), 1.5);
        const bar = el("rect", { x: x0, y: by, width: w, height: bh, rx: 3, fill: r.beyond_noise ? "var(--bar)" : "var(--noise)" }, s);
        const tag = (lv === "low" ? "Low " : "High ") + r.value_label;
        const tx = v >= 0 ? x(v) + 6 : x(v) - 6;
        if (r.beyond_noise) text(s, tx, by + 10, sign(v), { "text-anchor": v >= 0 ? "start" : "end", class: "lbl", "font-size": 11 });
        const hit = el("rect", { x: m.l, y: by - 1, width: W - m.l - m.r, height: bh + 2, fill: "transparent" }, s);
        const on = (e) => showTip(e, [
          { text: p.param_label },
          { text: `${tag}: ${sign(v)} pts OTD` },
          { text: r.beyond_noise ? `±${fmt(2 * r.delta_se)} pts = 2 SE, a real effect` : `Within noise (2 SE = ${fmt(2 * r.delta_se)} pts)` },
        ]);
        hit.addEventListener("mousemove", on);
        hit.addEventListener("mouseleave", hideTip);
        void bar;
      });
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
  function curve(id, title, key, unit, yMax, ticks, color, label) {
    const host = document.getElementById(id);
    header(host, title);
    const W = 440, H = 280, m = { l: 48, r: 16, t: 12, b: 40 };
    const s = svg(host, W, H, label);
    const rows = D.safety_stock;
    const x = lin(0, 6, m.l, W - m.r);
    const y = lin(0, yMax, H - m.b, m.t);
    yGrid(s, y, ticks, m.l, W - m.r, unit === "%" ? "%" : "");
    rows.forEach((r) => text(s, x(r.safety_stock_weeks), H - m.b + 18, r.safety_stock_weeks, { "text-anchor": "middle" }));
    text(s, (m.l + W - m.r) / 2, H - 4, "Safety stock (weeks of demand)", { "text-anchor": "middle" });
    const band = rows.map((r) => x(r.safety_stock_weeks) + "," + y(r[key + "_p90"])).concat(
      rows.slice().reverse().map((r) => x(r.safety_stock_weeks) + "," + y(r[key + "_p10"])));
    el("polygon", { points: band.join(" "), fill: "var(--band)" }, s);
    el("path", { d: rows.map((r, i) => (i ? "L" : "M") + x(r.safety_stock_weeks) + "," + y(r[key + "_mean"])).join(""), fill: "none", stroke: color, "stroke-width": 2 }, s);
    rows.forEach((r) => {
      const base = r.safety_stock_weeks === 2;
      el("circle", { cx: x(r.safety_stock_weeks), cy: y(r[key + "_mean"]), r: base ? 6 : 4, fill: color, stroke: "var(--surface-1)", "stroke-width": 2 }, s);
      if (base) text(s, x(2) + 9, y(r[key + "_mean"]) + + 18, "base", { class: "lbl", "font-size": 11 });
      const hit = el("rect", { x: x(r.safety_stock_weeks) - 28, y: m.t, width: 56, height: H - m.t - m.b, fill: "transparent" }, s);
      hit.addEventListener("mousemove", (e) => showTip(e, [
        { text: r.safety_stock_weeks + " weeks of safety stock" },
        { text: `OTD ${fmt(r.otd_pct_mean)}% (p10–p90 ${fmt(r.otd_pct_p10)}–${fmt(r.otd_pct_p90)})` },
        { text: `CTB attainment ${fmt(r.ctb_attainment_pct_mean)}%` },
        { text: `Processor-board inventory $${fmt(r.hpm_inventory_usd_m_mean)}m` },
      ]));
      hit.addEventListener("mouseleave", hideTip);
    });
  }
  curve("chart-ss-otd", "On-time delivery %", "otd_pct", "%", 100, [0, 25, 50, 75, 100], "var(--gb300)", "On-time delivery by safety stock weeks");
  curve("chart-ss-inv", "Average processor-board inventory, USD m", "hpm_inventory_usd_m", "", 400, [0, 100, 200, 300, 400], "var(--gb300)", "Processor board inventory by safety stock weeks");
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
