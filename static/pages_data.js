"use strict";
/* ---------- master data sheet ---------- */
const MCOLS = [
  ["serial_no", "Serial no", r => html`<a href="#/unit/${r.id}">${r.serial_no}</a>`, 1], ["model", "Model", r => r.model, 1], ["lot_no", "Production lot", r => r.lot_no, 1], ["mfg_date", "Mfg date", r => fd(r.mfg_date), 0],
  ["customer", "Customer", r => r.customer, 1], ["site_name", "Site", r => `${r.site_name || ""}, ${r.site_city || ""}`, 1], ["region", "Region", r => r.region, 0],
  ["po_number", "PO number", r => r.po_number || html`<span class="bad">none</span>`, 1], ["po_end", "PO ends", r => r.po_end ? html`${fd(r.po_end)} ${r.po_days_left <= 90 ? daysChip(r.po_days_left) : ""}` : "-", 1], ["po_status", "PO renewal", r => r.po_status || "-", 0],
  ["invoice_no", "Invoice no", r => r.invoice_no, 0], ["dispatch_date", "Dispatched", r => fd(r.dispatch_date), 1],
  ["commissioning_status", "Commissioning", r => statB(r.commissioning_status), 1], ["commissioned_date", "Commissioned on", r => fd(r.commissioned_date), 1], ["commissioned_by", "Commissioned by", r => r.commissioned_by || "-", 0],
  ["warranty_end", "Warranty till", r => html`${fd(r.warranty_end)} ${r.warranty_status === "In warranty" ? badge("in", "ok") : ""}`, 1], ["service_type", "Contract", r => r.service_type, 1],
  ["monthly_bill_amount", "Monthly bill", r => money(r.monthly_bill_amount), 1], ["bill_status", "This month's bill", r => r.bill_status ? html`${statB(r.bill_status)}` : "-", 1], ["last_billed_period", "Last billed", r => r.last_billed_period || "-", 0],
  ["billed_to_date", "Billed to date", r => money(r.billed_to_date), 0], ["criticality", "Criticality", r => r.criticality, 0], ["sla_hours", "SLA (h)", r => r.sla_hours, 0],
  ["open_complaints", "Open complaints", r => r.open_complaints ? badge(r.open_complaints, "bad") : 0, 1], ["total_breakdowns", "Breakdowns (all)", r => r.total_breakdowns, 1], ["breakdowns_90d", "Breakdowns (90d)", r => r.breakdowns_90d >= 2 ? badge(r.breakdowns_90d, "bad") : r.breakdowns_90d, 1],
  ["last_breakdown", "Last breakdown", r => fd(r.last_breakdown), 0], ["spares_cost", "Spares used (cost)", r => money(r.spares_cost), 0], ["last_pm_date", "Last PM", r => fd(r.last_pm_date), 0], ["next_pm_due", "Next PM due", r => html`${fd(r.next_pm_due)} ${r.pm_overdue ? badge("overdue", "bad") : ""}`, 1], ["status", "Unit status", r => r.status, 0]];
let MF = { q: "", customer: "", commissioning: "", service_type: "", region: "", lot: "", po_expiring: "" };
const colPref = () => { try { return JSON.parse(localStorage.getItem("mcols")) || null; } catch (e) { return null; } };
PAGES.master = async () => {
  const qs = new URLSearchParams(Object.entries(MF).filter(([, v]) => v)).toString();
  const d = await GET("/api/units?" + qs), pref = colPref();
  const vis = MCOLS.filter(c => pref ? pref.includes(c[0]) : c[3]);
  const canEdit = ["manager", "admin"].includes(ME.role);
  const warnN = d.units.filter(u => u.commissioning_status !== "Commissioned").length;
  return html`<div class="head"><div><h1>Master data sheet</h1><div class="sub">One row per serial number. Complaints, spares, billing, PO and commissioning all write back here. ${d.units.length} units, ${warnN} not commissioned.</div></div>
    <div class="row">${canEdit ? html`<button class="pri" data-act="newUnit">+ Add unit</button><button data-act="importUnits">Import CSV</button>` : ""}${ME.role !== "engineer" ? html`<a class="btn" href="/api/units.csv?${qs}" download>Export CSV</a>` : ""}<button data-act="pickCols">Columns</button></div></div>
  <div class="card"><div class="row"><input id="mq" placeholder="Search serial, PO, customer, site, invoice" value="${MF.q}" style="width:280px">
    <select id="mc">${sopts(LK.customers.map(c => c.name), MF.customer, "All customers")}</select><select id="mm">${sopts(["Pending", "Scheduled", "Commissioned", "Failed"], MF.commissioning, "Any commissioning")}</select>
    <select id="ms">${sopts(["Warranty", "AMC", "CMC", "Rental"], MF.service_type, "Any contract")}</select><select id="mr">${sopts(LK.regions, MF.region, "All regions")}</select><select id="ml">${sopts(LK.lots, MF.lot, "All lots")}</select>
    <select id="me"><option value="">Any PO date</option>${[30, 60, 90].map(n => html`<option value="${n}" ${String(n) === MF.po_expiring ? raw("selected") : ""}>PO ends within ${n}d / expired</option>`)}</select><button data-act="mfilter">Apply</button><button data-act="mreset">Reset</button></div></div>
  ${table(vis.map(c => ({ h: c[1], n: ["monthly_bill_amount", "billed_to_date", "spares_cost", "open_complaints", "total_breakdowns", "breakdowns_90d", "sla_hours"].includes(c[0]), f: r => c[2](r) })), d.units, { cls: "master", empty: "No units match the filters." })}`;
};
AFTER.master = () => { $("#mq").onkeydown = e => { if (e.key === "Enter") ACT.mfilter(); }; };
ACT.mfilter = () => { MF = { q: $("#mq").value.trim(), customer: $("#mc").value, commissioning: $("#mm").value, service_type: $("#ms").value, region: $("#mr").value, lot: $("#ml").value, po_expiring: $("#me").value }; refresh(); };
ACT.mreset = () => { MF = { q: "", customer: "", commissioning: "", service_type: "", region: "", lot: "", po_expiring: "" }; refresh(); };
ACT.pickCols = () => {
  const pref = colPref() || MCOLS.filter(c => c[3]).map(c => c[0]);
  modal("Choose columns", html`<div class="fgrid">${MCOLS.map(c => html`<label style="color:inherit"><input type="checkbox" value="${c[0]}" ${pref.includes(c[0]) ? raw("checked") : ""}> ${c[1]}</label>`)}</div><div class="row end"><button data-act="colsReset">Defaults</button><button class="pri" data-act="colsSave">Apply</button></div>`, true);
};
ACT.colsSave = () => { localStorage.setItem("mcols", JSON.stringify([...document.querySelectorAll("#modal input:checked")].map(i => i.value))); closeModal(); refresh(); };
ACT.colsReset = () => { localStorage.removeItem("mcols"); closeModal(); refresh(); };
ACT.importUnits = () => {
  modal("Import units from CSV", html`<p class="small mut">Header row with <code>serial_no</code> and <code>model</code>; optional: customer, po_number, lot_no, site_name, site_city, region, invoice_no, dispatch_date, install_date, service_type, monthly_bill_amount, warranty_start, warranty_end, criticality, sla_hours, next_pm_due. Existing serials are updated. PO numbers must already exist.</p>
  <input type="file" id="cf" accept=".csv,text/csv"><div class="row end" style="margin-top:12px"><button class="pri" data-act="doImport">Import</button></div><div id="impres"></div>`);
};
ACT.doImport = async () => { const f = $("#cf").files[0]; if (!f) return toast("Choose a file", true); const r = await POST("/api/units/import", { csv: await f.text() }); $("#impres").innerHTML = html`<div class="callout ${r.errors.length ? "warn" : ""}">Imported ${r.imported} rows. ${r.errors.length} problem(s).<br>${r.errors.slice(0, 15).map(e => html`${e}<br>`)}</div>`.s; if (r.imported) { await reloadLookups(); } };
function unitFields(u) {
  u = u || {}; const v = k => u[k];
  const prods = LK.products.map(p => ({ id: p.id, name: p.model + " - " + p.name }));
  return [{ name: "serial_no", label: "Serial number", value: v("serial_no"), required: 1 }, { name: "product_id", label: "Product", type: "select", options: opts(prods, v("product_id"), "id", "name") },
    { name: "lot_no", label: "Production lot / batch", value: v("lot_no") }, { name: "mfg_date", label: "Manufactured on", type: "date", value: v("mfg_date") },
    { name: "customer_id", label: "Customer", type: "select", options: opts(LK.customers, v("customer_id"), "id", "name", "-") }, { name: "po_id", label: "PO (contract)", type: "select", options: opts(LK.pos.map(p => ({ id: p.id, name: p.po_number })), v("po_id"), "id", "name", "- none -") },
    { name: "site_name", label: "Site name", value: v("site_name") }, { name: "site_city", label: "Site city", value: v("site_city") }, { name: "region", label: "Region", value: v("region") },
    { name: "invoice_no", label: "Sales invoice no", value: v("invoice_no") }, { name: "dispatch_date", label: "Dispatch date", type: "date", value: v("dispatch_date") }, { name: "install_date", label: "Installation date", type: "date", value: v("install_date") },
    { name: "warranty_start", label: "Warranty start", type: "date", value: v("warranty_start") }, { name: "warranty_end", label: "Warranty end", type: "date", value: v("warranty_end") },
    { name: "service_type", label: "Service contract", type: "select", options: sopts(["Warranty", "AMC", "CMC", "Rental"], v("service_type")) }, { name: "monthly_bill_amount", label: "Monthly bill (INR)", type: "number", value: v("monthly_bill_amount") || 0, attrs: 'min="0" step="0.01"' },
    { name: "criticality", label: "Criticality", type: "select", options: sopts(["High", "Medium", "Low"], v("criticality") || "Medium") }, { name: "sla_hours", label: "SLA response (hours)", type: "number", value: v("sla_hours") || 48 },
    { name: "last_pm_date", label: "Last PM", type: "date", value: v("last_pm_date") }, { name: "next_pm_due", label: "Next PM due", type: "date", value: v("next_pm_due") },
    { name: "status", label: "Unit status", type: "select", options: sopts(["Active", "Under Repair", "Decommissioned"], v("status") || "Active") }, { name: "remarks", label: "Remarks", value: v("remarks") }];
}
ACT.newUnit = () => formModal("Add unit to master data", unitFields(), "Create", async v => { const r = await POST("/api/units", v); await reloadLookups(); location.hash = "#/unit/" + r.id; }, true);

/* ---------- unit detail ---------- */
PAGES.unit = async (id) => {
  const d = await GET("/api/units/" + id), u = d.unit, canEdit = ["manager", "admin"].includes(ME.role);
  return html`<div class="head"><div><a href="#/master">&larr; Master data</a><h1>${u.serial_no} <span class="mut" style="font-weight:400">${u.model}</span> ${statB(u.commissioning_status)} ${u.repeat_flag ? badge("repeat breakdowns", "bad") : ""}</h1><div class="sub">${u.customer} &middot; ${u.site_name || ""}, ${u.site_city || ""}</div></div>
    <div class="row">${["manager", "admin", "engineer"].includes(ME.role) ? html`<button data-act="doCommission" data-id="${u.id}">Update commissioning</button>` : ""}${canEdit ? html`<button class="pri" data-act="editUnit" data-id="${u.id}">Edit</button>` : ""}</div></div>
  <div class="grid g3">
   <div class="card"><h2>Contract &amp; billing</h2><dl class="kv"><dt>PO number</dt><dd>${u.po_number || html`<span class="bad">none linked</span>`}</dd><dt>PO period</dt><dd>${fd(u.po_start)} to ${fd(u.po_end)} ${u.po_days_left != null ? daysChip(u.po_days_left) : ""}</dd><dt>PO renewal</dt><dd>${u.po_status || "-"}</dd><dt>Contract</dt><dd>${u.service_type}</dd><dt>Monthly bill</dt><dd>${money(u.monthly_bill_amount)}</dd>
     <dt>This month</dt><dd>${u.bill_status ? statB(u.bill_status) : "-"} ${u.bill_block_reason || ""}</dd><dt>Last billed</dt><dd>${u.last_billed_period || "-"}</dd><dt>Billed to date</dt><dd>${money(u.billed_to_date)}</dd></dl></div>
   <div class="card"><h2>Product &amp; lifecycle</h2><dl class="kv"><dt>Production lot</dt><dd>${u.lot_no || "-"}</dd><dt>Invoice</dt><dd>${u.invoice_no || "-"}</dd><dt>Dispatched</dt><dd>${fd(u.dispatch_date)}</dd><dt>Installed</dt><dd>${fd(u.install_date)}</dd><dt>Commissioned</dt><dd>${fd(u.commissioned_date)} ${u.commissioned_by ? "by " + u.commissioned_by : ""}</dd>
     <dt>Warranty</dt><dd>${fd(u.warranty_start)} to ${fd(u.warranty_end)} ${u.warranty_status === "In warranty" ? badge("in warranty", "ok") : ""}</dd><dt>Last / next PM</dt><dd>${fd(u.last_pm_date)} / ${fd(u.next_pm_due)} ${u.pm_overdue ? badge("overdue", "bad") : ""}</dd><dt>Criticality / SLA</dt><dd>${u.criticality}, ${u.sla_hours}h</dd></dl></div>
   <div class="card"><h2>Service record</h2><dl class="kv"><dt>Open complaints</dt><dd>${u.open_complaints}</dd><dt>All breakdowns</dt><dd>${u.total_breakdowns}</dd><dt>Last 90 days</dt><dd>${u.breakdowns_90d}</dd><dt>Last breakdown</dt><dd>${fd(u.last_breakdown)}</dd><dt>Spares cost</dt><dd>${money(u.spares_cost)}</dd><dt>Remarks</dt><dd>${u.remarks || "-"}</dd></dl></div></div>
  <div class="grid g2"><div class="card"><h2>Breakdown history</h2>${table([{ h: "Ticket", f: r => html`<a href="#/complaints/${r.id}">${r.ticket_no}</a>` }, { h: "Sev", f: r => sevB(r.severity) }, { h: "Category", f: r => r.category }, { h: "Failed part / lot", f: r => r.failed_part ? `${r.failed_part} / ${r.failed_part_lot || "?"}` : "-" }, { h: "Status", f: r => statB(r.status) }, { h: "Logged", f: r => fd(r.created_at) }], d.complaints, { empty: "No complaints yet." })}</div>
   <div class="card"><h2>Billing history</h2>${table([{ h: "Period", f: r => r.period }, { h: "Amount", n: 1, f: r => money(r.amount) }, { h: "Status", f: r => statB(r.status) }, { h: "Invoice / reason", f: r => r.invoice_no || r.block_reason || "" }], d.bills, { empty: "No bills." })}
   <h3>Spares consumed</h3>${table([{ h: "Date", f: r => fd(r.ts) }, { h: "Part", f: r => `${r.part_no} ${r.name}` }, { h: "Qty", n: 1, f: r => r.qty }, { h: "Cost", n: 1, f: r => money(r.cost) }, { h: "Ticket", f: r => r.ticket_no }], d.spares, { empty: "None." })}</div></div>
  <div class="card"><h2>Complete movement log</h2><ul class="tl">${d.events.map(e => html`<li><div class="t">${fdt(e.ts)} &middot; ${e.type}${e.by_user ? " &middot; " + e.by_user : ""}</div>${e.summary}</li>`)}</ul></div>`;
};
ACT.editUnit = async el => { const d = await GET("/api/units/" + el.dataset.id); formModal("Edit " + d.unit.serial_no, unitFields(d.unit), "Save", async v => { await PUT("/api/units/" + el.dataset.id, v); refresh(); }, true); };
ACT.doCommission = async el => {
  formModal("Commissioning status", [{ name: "commissioning_status", label: "Status", type: "select", options: sopts(["Pending", "Scheduled", "Commissioned", "Failed"]) }, { name: "commissioned_date", label: "Commissioned on (if commissioned)", type: "date", value: TODAY }, { name: "note", label: "Note", type: "textarea" }], "Save",
    async v => { await POST(`/api/units/${el.dataset.id}/commission`, v); refresh(); });
};

/* ---------- POs ---------- */
PAGES.pos = async () => {
  const d = await GET("/api/pos"), mgr = ["manager", "admin"].includes(ME.role);
  return html`<div class="head"><div><h1>Purchase orders &amp; renewals</h1><div class="sub">Billing is blocked automatically for units whose PO has expired, lapsed or run out of value.</div></div>${mgr ? html`<button class="pri" data-act="newPO">+ New PO</button>` : ""}</div>
  ${table([{ h: "PO number", f: r => r.po_number }, { h: "Customer", f: r => r.customer }, { h: "Type", f: r => r.service_type }, { h: "Valid", f: r => `${fd(r.start_date)} - ${fd(r.end_date)}` }, { h: "Time left", f: r => ["Renewed", "Closed"].includes(r.renewal_status) ? "-" : daysChip(r.days_left) },
    { h: "Renewal", f: r => badge(r.renewal_status, { Active: "", "Renewal Initiated": "info", Renewed: "ok", Lapsed: "bad", Closed: "" }[r.renewal_status]) }, { h: "Units", n: 1, f: r => r.units }, { h: "Monthly", n: 1, f: r => money(r.monthly_value) },
    { h: "PO value", n: 1, f: r => money(r.po_value) }, { h: "Billed", n: 1, f: r => html`${money(r.billed)} ${r.po_value ? html`<div class="bar"><i style="width:${Math.min(100, r.billed / r.po_value * 100)}%"></i></div>` : ""}` },
    { h: "", f: r => mgr ? html`<div class="row"><button class="sm" data-act="editPO" data-id="${r.id}">Edit</button>${!["Renewed", "Closed"].includes(r.renewal_status) ? html`<button class="sm pri" data-act="renewPO" data-id="${r.id}">Renew</button>` : ""}</div>` : "" }], d.pos)}`;
};
let POS = [];
const poFields = p => { p = p || {}; return [{ name: "po_number", label: "PO number", value: p.po_number, required: 1 }, { name: "customer_id", label: "Customer", type: "select", options: opts(LK.customers, p.customer_id) }, { name: "po_date", label: "PO date", type: "date", value: p.po_date },
  { name: "start_date", label: "Valid from", type: "date", value: p.start_date, required: 1 }, { name: "end_date", label: "Valid to", type: "date", value: p.end_date, required: 1 }, { name: "po_value", label: "PO value (INR)", type: "number", value: p.po_value || 0, attrs: 'min="0"' },
  { name: "service_type", label: "Type", type: "select", options: sopts(["AMC", "CMC", "Rental", "Spares"], p.service_type) }]; };
ACT.newPO = () => formModal("New PO", poFields(), "Create", async v => { await POST("/api/pos", v); await reloadLookups(); refresh(); }, true);
ACT.editPO = async el => {
  const p = (await GET("/api/pos")).pos.find(x => x.id == el.dataset.id);
  formModal("Edit " + p.po_number, [...poFields(p), { name: "renewal_status", label: "Renewal status", type: "select", options: sopts(["Active", "Renewal Initiated", "Renewed", "Lapsed", "Closed"], p.renewal_status) }, { name: "renewal_notes", label: "Renewal notes (who is following up, quote ref...)", type: "textarea", value: p.renewal_notes }], "Save", async v => { await PUT("/api/pos/" + p.id, v); await reloadLookups(); refresh(); }, true);
};
ACT.renewPO = async el => {
  const p = (await GET("/api/pos")).pos.find(x => x.id == el.dataset.id), nx = new Date(p.end_date); nx.setDate(nx.getDate() + 1); const s = nx.toISOString().slice(0, 10), e = new Date(nx); e.setFullYear(e.getFullYear() + 1); e.setDate(e.getDate() - 1);
  formModal("Renew " + p.po_number, [{ name: "po_number", label: "New PO number (from client)", required: 1 }, { name: "start_date", label: "Valid from", type: "date", value: s }, { name: "end_date", label: "Valid to", type: "date", value: e.toISOString().slice(0, 10) }, { name: "po_value", label: "New PO value (INR)", type: "number", value: p.po_value }],
    "Renew & move units", async v => { const r = await POST(`/api/pos/${p.id}/renew`, v); toast(`${r.units_moved} unit(s) moved to the new PO`); await reloadLookups(); refresh(); });
};

/* ---------- billing ---------- */
let BP = "";
PAGES.billing = async () => {
  BP = BP || TODAY.slice(0, 7);
  const d = await GET("/api/bills?period=" + BP), sum = s => d.bills.filter(b => b.status === s);
  const tot = a => a.reduce((x, b) => x + b.amount, 0);
  return html`<div class="head"><div><h1>Monthly billing</h1><div class="sub">Each unit's bill is validated against its PO (valid dates, renewal status, remaining value) and commissioning before it can be raised.</div></div>
    <div class="row"><input type="month" id="bp" value="${BP}" max="${TODAY.slice(0, 7)}"><button data-act="bgo">Show</button><button class="pri" data-act="bgen">Generate / re-check</button></div></div>
  <div class="kpis"><div class="kpi"><b>${sum("Ready").length}</b><span>Ready to raise (${money(tot(sum("Ready")))})</span></div><div class="kpi bad"><b>${sum("Blocked").length}</b><span>Blocked (${money(tot(sum("Blocked")))} at risk)</span></div><div class="kpi"><b>${sum("Raised").length}</b><span>Raised (${money(tot(sum("Raised")))})</span></div></div>
  ${sum("Ready").length ? html`<div class="row" style="margin-bottom:10px"><button data-act="raiseAll">Raise all ${sum("Ready").length} ready bills...</button></div>` : ""}
  ${table([{ h: "Unit", f: r => html`<a href="#/unit/${r.unit_id}">${r.serial_no}</a>` }, { h: "Customer", f: r => r.customer }, { h: "PO", f: r => r.po_number || "-" }, { h: "PO ends", f: r => fd(r.po_end) }, { h: "Amount", n: 1, f: r => money(r.amount) }, { h: "Status", f: r => statB(r.status) },
    { h: "Invoice / reason", f: r => r.invoice_no || html`<span class="bad">${r.block_reason || ""}</span>` }, { h: "", f: r => r.status === "Ready" ? html`<button class="sm pri" data-act="raiseBill" data-id="${r.id}">Raise</button>` : "" }], d.bills, { empty: "No bills for this month yet. Press Generate." })}`;
};
ACT.bgo = () => { BP = $("#bp").value; refresh(); };
ACT.bgen = async () => { BP = $("#bp").value || BP; const r = await POST("/api/bills/generate", { period: BP }); toast(`${r.ready} ready, ${r.blocked} blocked, ${r.skipped} warranty units skipped`); refresh(); };
ACT.raiseBill = el => formModal("Raise bill", [{ name: "invoice_no", label: "Invoice number from accounts system", required: 1 }], "Mark raised", async v => { await POST(`/api/bills/${el.dataset.id}/raise`, v); refresh(); });
ACT.raiseAll = async () => {
  const p = prompt("Invoice number prefix (each bill gets prefix-<bill id>):", "INV-" + BP.replace("-", "")); if (!p) return;
  const d = await GET("/api/bills?period=" + BP); let n = 0;
  for (const b of d.bills.filter(x => x.status === "Ready")) { await POST(`/api/bills/${b.id}/raise`, { invoice_no: `${p}-${b.id}` }); n++; }
  toast(n + " bills raised"); refresh();
};
