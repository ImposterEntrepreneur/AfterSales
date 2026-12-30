"use strict";
/* ---------- tiny toolkit: auto-escaping html`` templates, delegated events ---------- */
class Raw { constructor(s) { this.s = s; } }
const raw = s => new Raw(s);
const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const one = v => v instanceof Raw ? v.s : Array.isArray(v) ? v.map(one).join("") : esc(v);
function html(strs, ...vals) { let o = ""; strs.forEach((s, i) => { o += s; if (i < vals.length) o += one(vals[i]); }); return new Raw(o); }
const $ = s => document.querySelector(s);
const ACT = {};   // data-act handlers
let ME = null, LK = null, DEMO = false, TODAY = "";

async function api(method, path, body) {
  const r = await fetch(path, { method, headers: { "Content-Type": "application/json", "X-Requested-With": "fetch" }, body: body ? JSON.stringify(body) : undefined });
  const j = await r.json().catch(() => ({ error: "Unexpected response" }));
  if (r.status === 401 && path !== "/api/login") { ME = null; showLogin(); throw new Error("Please sign in"); }
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
const GET = p => api("GET", p), POST = (p, b) => api("POST", p, b || {}), PUT = (p, b) => api("PUT", p, b || {});
function toast(msg, err) { const d = document.createElement("div"); d.className = "t-i" + (err ? " err" : ""); d.textContent = msg; $("#toast").append(d); setTimeout(() => d.remove(), err ? 6000 : 3200); }
async function guard(fn) { try { return await fn(); } catch (e) { if (e.message !== "Please sign in") toast(e.message, true); } }

/* ---------- formatting ---------- */
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const fd = d => d ? `${+d.slice(8, 10)} ${MON[+d.slice(5, 7) - 1]} ${d.slice(0, 4)}` : "-";
const fdt = d => d ? fd(d) + " " + d.slice(11, 16) : "-";
const money = v => v == null ? "-" : "\u20B9" + Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 });
const num = v => v == null ? "-" : v;
function badge(t, kind) { return html`<span class="b ${kind || ""}">${t}</span>`; }
const SEV = { Critical: "bad", Major: "warn", Minor: "" };
const STAT = { Open: "bad", Assigned: "info", "In Progress": "info", "Awaiting Parts": "warn", "Pending Verification": "warn", Resolved: "ok",
  Pending: "warn", Scheduled: "info", Commissioned: "ok", Failed: "bad", Ready: "ok", Blocked: "bad", Raised: "info", Short: "bad", Requested: "warn", Issued: "ok", Consumed: "", Cancelled: "",
  Matched: "ok", Variance: "bad", Resolved_: "ok", Active: "ok", Available: "ok", "On Job": "info", Travelling: "info", "Off Duty": "", "On Leave": "" };
const sevB = s => badge(s, SEV[s]);
const statB = s => badge(s, STAT[s]);
function daysChip(n) { if (n == null) return "-"; const k = n < 0 ? "bad" : n <= 30 ? "bad" : n <= 60 ? "warn" : "info"; return badge(n < 0 ? `expired ${-n}d ago` : `${n} days`, k); }
function slaChip(c) { if (c.status === "Resolved") return ""; const ms = new Date(c.sla_due.replace(" ", "T")) - new Date(); const h = Math.round(ms / 36e5); return h < 0 ? badge(`SLA breached ${-h}h`, "bad") : badge(`SLA ${h}h left`, h < 6 ? "warn" : ""); }
function table(cols, data, opt) {
  opt = opt || {};
  if (!data.length) return html`<div class="empty">${opt.empty || "Nothing to show."}</div>`;
  return html`<div class="tw ${opt.cls || ""}"><table><thead><tr>${cols.map(c => html`<th class="${c.n ? "n" : ""}">${c.h}</th>`)}</tr></thead>
  <tbody>${data.map(r => html`<tr>${cols.map(c => html`<td class="${c.n ? "n" : ""}">${c.f(r)}</td>`)}</tr>`)}</tbody></table></div>`;
}
const opts = (list, sel, valK = "id", labK = "name", blank) => html`${blank != null ? html`<option value="">${blank}</option>` : ""}${list.map(o => html`<option value="${o[valK]}" ${String(o[valK]) === String(sel) ? raw("selected") : ""}>${o[labK]}</option>`)}`;
const sopts = (list, sel, blank) => html`${blank != null ? html`<option value="">${blank}</option>` : ""}${list.map(o => html`<option ${o === sel ? raw("selected") : ""}>${o}</option>`)}`;

/* ---------- modal + generic form ---------- */
function modal(title, body, wide) {
  const m = $("#modal"); m.hidden = false;
  m.innerHTML = html`<div class="dlg ${wide ? "wide" : ""}" role="dialog" aria-modal="true"><h2><span>${title}</span><button class="sm" data-act="closeModal" aria-label="Close">&times;</button></h2>${body}</div>`.s;
  const f = m.querySelector("input,select,textarea"); if (f) f.focus();
}
const closeModal = () => { $("#modal").hidden = true; $("#modal").innerHTML = ""; };
ACT.closeModal = closeModal;
function field(f) {
  const v = f.value == null ? "" : f.value, req = f.required ? raw("required") : "";
  let inp;
  if (f.type === "select") inp = html`<select name="${f.name}" ${req}>${f.options}</select>`;
  else if (f.type === "textarea") inp = html`<textarea name="${f.name}" ${req}>${v}</textarea>`;
  else inp = html`<input name="${f.name}" type="${f.type || "text"}" value="${v}" ${req} ${f.attrs ? raw(f.attrs) : ""}>`;
  return html`<div class="f"><label>${f.label}${f.required ? " *" : ""}</label>${inp}</div>`;
}
function formModal(title, fields, submitLabel, onSubmit, wide) {
  modal(title, html`<form data-form="generic"><div class="${wide ? "fgrid" : ""}">${fields.map(field)}</div><div class="row end"><button type="button" data-act="closeModal">Cancel</button><button class="pri">${submitLabel}</button></div></form>`, wide);
  $("#modal form").onsubmit = async e => {
    e.preventDefault(); const fd_ = Object.fromEntries(new FormData(e.target));
    const b = e.target.querySelector("button.pri"); b.disabled = true;
    try { await onSubmit(fd_); closeModal(); } catch (er) { toast(er.message, true); } finally { b.disabled = false; }
  };
}
document.addEventListener("click", e => {
  const t = e.target.closest("[data-act]"); if (!t) { if (e.target.id === "modal") closeModal(); return; }
  const fn = ACT[t.dataset.act]; if (fn) { e.preventDefault(); guard(() => fn(t, e)); }
});
document.addEventListener("keydown", e => { if (e.key === "Escape" && !$("#modal").hidden) closeModal(); });

/* ---------- shell, nav, router ---------- */
const NAV = {
  admin: [["dashboard", "Dashboard"], ["complaints", "Complaints"], ["master", "Master Data"], ["pos", "POs & Renewals"], ["billing", "Billing"], ["engineers", "Engineers"], ["inventory", "Inventory"], ["recon", "Spare Reconciliation"], ["reports", "Monthly Reports"], ["outbox", "Client Messages"], ["users", "Users"]],
  manager: [["dashboard", "Dashboard"], ["complaints", "Complaints"], ["master", "Master Data"], ["pos", "POs & Renewals"], ["billing", "Billing"], ["engineers", "Engineers"], ["inventory", "Inventory"], ["recon", "Spare Reconciliation"], ["reports", "Monthly Reports"], ["outbox", "Client Messages"]],
  csr: [["dashboard", "Dashboard"], ["complaints", "Complaints"], ["master", "Master Data"], ["pos", "POs & Renewals"], ["engineers", "Engineers"], ["reports", "Monthly Reports"], ["outbox", "Client Messages"]],
  engineer: [["complaints", "My Jobs"], ["engineers", "My Day & Van"], ["recon", "My Van Count"], ["master", "Unit Lookup"]],
  store: [["dashboard", "Dashboard"], ["inventory", "Inventory"], ["recon", "Spare Reconciliation"], ["master", "Master Data"], ["reports", "Monthly Reports"]],
  billing: [["dashboard", "Dashboard"], ["billing", "Billing"], ["pos", "POs & Renewals"], ["master", "Master Data"], ["reports", "Monthly Reports"]],
};
const PAGES = {};   // name -> async (arg, rest) => Raw ; may set PAGES_AFTER
const AFTER = {};   // name -> fn run after render
async function route() {
  if (!ME) return;
  const parts = (location.hash.replace(/^#\/?/, "") || "").split("/");
  let name = parts[0] || NAV[ME.role][0][0];
  if (!NAV[ME.role].some(n => n[0] === name) && !(["unit"].includes(name))) name = NAV[ME.role][0][0];
  const active = name === "unit" ? "master" : name;
  $("#nav").innerHTML = NAV[ME.role].map(n => html`<a href="#/${n[0]}" class="${n[0] === active ? "on" : ""}">${n[1]}</a>`).map(x => x.s).join("");
  const v = $("#view"); v.innerHTML = '<p class="mut">Loading...</p>';
  try {
    const page = await PAGES[name](parts[1], parts.slice(2));
    v.innerHTML = page.s; if (AFTER[name]) AFTER[name](parts[1]);
    window.scrollTo(0, 0);
  } catch (e) { if (e.message !== "Please sign in") v.innerHTML = html`<div class="callout bad">${e.message}</div>`.s; }
}
window.addEventListener("hashchange", route);
const refresh = () => route();

function showLogin() {
  $("#app").innerHTML = html`<form class="login" id="lf"><h1>After-Sales Control</h1><p class="mut">Sign in to continue</p>
  <div class="f"><label>Username</label><input name="username" autocomplete="username" required autofocus></div>
  <div class="f"><label>Password</label><input name="password" type="password" autocomplete="current-password" required></div>
  <button class="pri" style="width:100%">Sign in</button>
  <p class="small mut">Demo logins (password <b>demo1234</b>): manager, csr, store, billing, admin, and engineers ravi / imran / deepa / karan.</p></form>`.s;
  $("#lf").onsubmit = async e => { e.preventDefault(); try { await POST("/api/login", Object.fromEntries(new FormData(e.target))); await boot(); } catch (er) { toast(er.message, true); } };
}
async function boot() {
  try { const m = await GET("/api/me"); ME = m.user; DEMO = m.demo; TODAY = m.today; } catch (e) { return showLogin(); }
  LK = await GET("/api/lookups");
  $("#app").innerHTML = html`<div class="shell"><nav class="side"><div class="brand">After-Sales Control<small>Service, spares &amp; contracts</small></div><div id="nav"></div></nav>
  <div class="main"><div class="top"><span class="mut">${fd(TODAY)}</span><span class="who">${ME.name} &middot; <b>${ME.role}</b> &nbsp;<button class="sm" data-act="logout">Sign out</button></span></div><div class="view" id="view"></div></div></div>`.s;
  route();
}
ACT.logout = async () => { await POST("/api/logout"); ME = null; showLogin(); };
const reloadLookups = async () => { LK = await GET("/api/lookups"); };

/* ---------- dashboard ---------- */
function barChart(trend) {
  const W = 520, H = 190, pad = 28, max = Math.max(1, ...trend.map(t => Math.max(t.logged, t.resolved)));
  const bw = (W - pad * 2) / trend.length;
  let s = `<svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Complaints logged versus resolved per month">`;
  [0, .5, 1].forEach(f => { const y = H - 26 - f * (H - 50); s += `<line x1="${pad}" x2="${W - 6}" y1="${y}" y2="${y}" stroke="#e3e8ee"/><text x="${pad - 4}" y="${y + 4}" font-size="10" fill="#617080" text-anchor="end">${Math.round(max * f)}</text>`; });
  trend.forEach((t, i) => {
    const x = pad + i * bw + bw * .15, w = bw * .33;
    [[t.logged, "#2563eb"], [t.resolved, "#0d9488"]].forEach(([v, col], k) => {
      const h = v / max * (H - 50); s += `<rect x="${x + k * (w + 3)}" y="${H - 26 - h}" width="${w}" height="${h}" fill="${col}" rx="2"><title>${esc(t.period)}: ${v}</title></rect>`;
      if (v) s += `<text x="${x + k * (w + 3) + w / 2}" y="${H - 29 - h}" font-size="10" text-anchor="middle" fill="#3e4c59">${v}</text>`;
    });
    s += `<text x="${pad + i * bw + bw / 2}" y="${H - 8}" font-size="11" text-anchor="middle" fill="#617080">${MON[+t.period.slice(5) - 1]}</text>`;
  });
  return raw(s + "</svg>");
}
let LOTTAB = "part";
PAGES.dashboard = async () => {
  const d = await GET("/api/dashboard"), k = d.kpis;
  const tile = (n, label, href, kind) => html`<a class="kpi ${kind || ""}" href="${href}"><b>${n == null ? "-" : n}</b><span>${label}</span></a>`;
  const maxCat = Math.max(1, ...d.by_category.map(c => c.n));
  return html`<div class="head"><div><h1>Dashboard</h1><div class="sub">Live view of breakdowns, contracts and spares</div></div></div>
  <div class="kpis">
    ${tile(k.open_complaints, "Open complaints", "#/complaints")}
    ${tile(k.critical_open, "Critical open", "#/complaints", k.critical_open ? "bad" : "")}
    ${tile(k.sla_breached, "SLA breached", "#/complaints", k.sla_breached ? "bad" : "")}
    ${tile(k.awaiting_parts, "Waiting for parts", "#/inventory", k.awaiting_parts ? "warn" : "")}
    ${tile(k.pending_verification, "Awaiting client code", "#/complaints")}
    ${tile(k.mttr_hours_30d == null ? "-" : k.mttr_hours_30d + "h", "Avg time to resolve (30d)", "#/engineers")}
    ${tile(k.po_expiring_30, "POs expiring in 30 days", "#/pos", k.po_expiring_30 ? "warn" : "")}
    ${tile(k.po_expired_active, "Expired POs with live units", "#/pos", k.po_expired_active ? "bad" : "")}
    ${tile(k.units_uncommissioned, "Units not commissioned", "#/master", k.units_uncommissioned ? "warn" : "")}
    ${tile(k.bills_blocked, "Bills blocked this month", "#/billing", k.bills_blocked ? "bad" : "")}
    ${tile(k.parts_short, "Spare lines short", "#/inventory", k.parts_short ? "bad" : "")}
    ${tile(k.below_reorder, "Parts at/below reorder", "#/inventory", k.below_reorder ? "warn" : "")}
  </div>
  <div class="grid g21">
    <div class="card"><h2>Major &amp; critical breakdowns <span class="mut small">(open + last 30 days)</span></h2>
      ${table([{ h: "Ticket", f: r => html`<a href="#/complaints/${r.id}">${r.ticket_no}</a>` }, { h: "Sev", f: r => sevB(r.severity) }, { h: "Unit", f: r => html`<a href="#/unit/${r.unit_id}">${r.serial_no}</a>` },
        { h: "Customer", f: r => r.customer }, { h: "Category", f: r => r.category }, { h: "Status", f: r => statB(r.status) }, { h: "Engineer", f: r => r.engineer || "-" }], d.major, { empty: "No major breakdowns." })}</div>
    <div class="card"><h2>Complaints per month</h2>${barChart(d.trend)}<div class="legend"><span><i style="background:#2563eb"></i>Logged</span><span><i style="background:#0d9488"></i>Resolved</span></div>
      <h3>By category (90 days)</h3>${d.by_category.map(c => html`<div class="row small" style="margin-bottom:4px"><span style="width:130px">${c.category}</span><div class="bar sp"><i style="width:${c.n / maxCat * 100}%"></i></div><b>${c.n}</b></div>`)}</div>
  </div>
  <div class="card"><h2>Repeated breakdowns <span class="mut small">(units with 2+ complaints in 90 days)</span></h2>
    ${table([{ h: "Serial", f: r => html`<a href="#/unit/${r.unit_id}">${r.serial_no}</a>` }, { h: "Model", f: r => r.model }, { h: "Customer", f: r => r.customer }, { h: "Breakdowns", n: 1, f: r => badge(r.n, r.n >= 4 ? "bad" : "warn") },
      { h: "Major/Critical", n: 1, f: r => r.major_n }, { h: "Categories", f: r => r.cats }, { h: "Avg gap (days)", n: 1, f: r => r.n > 1 ? Math.max(1, Math.round((new Date(r.last_at.replace(" ", "T")) - new Date(r.first_at.replace(" ", "T"))) / 864e5 / (r.n - 1))) : "-" }, { h: "Last", f: r => fd(r.last_at) }], d.repeat_units, { empty: "No repeat breakdowns." })}</div>
  <div class="card"><h2>Lot-wise repeated issues <span class="mut small">(last 180 days)</span></h2>
    <div class="tabs"><a data-act="lottab" data-t="part" class="${LOTTAB === "part" ? "on" : ""}">Failed part lot</a><a data-act="lottab" data-t="prod" class="${LOTTAB === "prod" ? "on" : ""}">Production lot of unit</a></div>
    ${LOTTAB === "part" ? html`<p class="small mut">Same component, same supplier lot, failing in the field. Ask purchase/quality for a lot recall or containment.</p>${table([
      { h: "Part", f: r => html`${r.part_no} ${r.name}` }, { h: "Lot", f: r => badge(r.lot, "bad") }, { h: "Failures", n: 1, f: r => r.n }, { h: "Units", n: 1, f: r => r.units }, { h: "Customers", n: 1, f: r => r.customers }, { h: "First", f: r => fd(r.first_at) }, { h: "Latest", f: r => fd(r.last_at) }], d.part_lots, { empty: "No lot-wise repeats." })}`
      : html`<p class="small mut">Fault category repeating across units built in the same production lot.</p>${table([
      { h: "Model", f: r => r.model }, { h: "Production lot", f: r => badge(r.lot_no, "warn") }, { h: "Fault category", f: r => r.category }, { h: "Complaints", n: 1, f: r => r.n }, { h: "Units affected", n: 1, f: r => `${r.units} of ${r.lot_size}` }, { h: "Lot failure rate", n: 1, f: r => Math.round(r.units / r.lot_size * 100) + "%" }], d.prod_lots, { empty: "No production-lot clusters." })}`}</div>
  <div class="grid g2">
    <div class="card"><h2>PO expiry &amp; renewals <span class="mut small">(next 90 days and already expired)</span></h2>
      ${table([{ h: "PO", f: r => r.po_number }, { h: "Customer", f: r => r.customer }, { h: "Ends", f: r => fd(r.end_date) }, { h: "", f: r => daysChip(r.days_left) }, { h: "Renewal", f: r => badge(r.renewal_status, r.renewal_status === "Active" ? "" : "info") },
        { h: "Units", n: 1, f: r => r.units }, { h: "Monthly value", n: 1, f: r => money(r.monthly_value) }], d.po_expiry, { empty: "No POs expiring." })}<p class="small"><a href="#/pos">Manage renewals &rarr;</a></p></div>
    <div class="card"><h2>Spares: shortages &amp; reorder</h2>
      <h3>Short for open complaints</h3>${table([{ h: "Part", f: r => html`${r.part_no} ${r.name}` }, { h: "Qty short", n: 1, f: r => r.needed }, { h: "Jobs", n: 1, f: r => r.complaints }, { h: "Lead time", n: 1, f: r => r.lead_time_days + "d" }], d.shortages, { empty: "No open shortages." })}
      <h3>At or below reorder level</h3>${table([{ h: "Part", f: r => html`${r.part_no} ${r.name}` }, { h: "On hand", n: 1, f: r => badge(r.qty, r.qty === 0 ? "bad" : "warn") }, { h: "Reorder at", n: 1, f: r => r.reorder_level }], d.below_reorder, { empty: "All above reorder level." })}</div>
  </div>
  <div class="card"><h2>Engineers right now</h2>${table([{ h: "Engineer", f: r => r.name }, { h: "Region", f: r => r.region }, { h: "Status", f: r => statB(r.status) }, { h: "On job", f: r => r.current_ticket ? html`<a href="#/complaints/${r.current_complaint_id}">${r.current_ticket}</a> ${r.current_site || ""}, ${r.current_city || ""}` : "-" },
    { h: "Open jobs", n: 1, f: r => r.open_jobs }, { h: "Waiting for code", n: 1, f: r => r.pending_code }, { h: "30d closed", n: 1, f: r => r.stats.closed }, { h: "SLA met", n: 1, f: r => r.stats.sla_pct == null ? "-" : r.stats.sla_pct + "%" }], d.engineers)}</div>`;
};
ACT.lottab = el => { LOTTAB = el.dataset.t; refresh(); };

boot();
