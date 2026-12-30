"use strict";
/* ---------- inventory ---------- */
let INVTAB = "parts";
PAGES.inventory = async () => {
  const canStore = ["store", "manager", "admin"].includes(ME.role);
  const tabs = [["parts", "Parts & availability"], ["queue", "Store queue"], ["vans", "Engineer vans"], ["moves", "Movement ledger"]];
  let body;
  if (INVTAB === "parts") {
    const d = await GET("/api/parts");
    body = html`${canStore ? html`<div class="row" style="margin-bottom:10px"><button class="pri" data-act="receive">+ Receive stock</button><button data-act="newPart">+ New part</button></div>` : ""}
    ${table([{ h: "Part", f: r => html`<b>${r.part_no}</b> ${r.name}${r.critical ? " " + badge("critical", "warn") : ""}` }, { h: "In store", n: 1, f: r => r.central }, { h: "Reserved for jobs", n: 1, f: r => r.reserved }, { h: "Free", n: 1, f: r => badge(r.available, r.available <= 0 ? "bad" : r.available <= r.reorder_level ? "warn" : "ok") },
      { h: "On vans", n: 1, f: r => r.in_vans }, { h: "Needed by open jobs", n: 1, f: r => r.needed_open }, { h: "Short", n: 1, f: r => r.short ? badge(r.short, "bad") : 0 }, { h: "Reorder at", n: 1, f: r => r.reorder_level }, { h: "Lead time", n: 1, f: r => r.lead_time_days + "d" }, { h: "Unit cost", n: 1, f: r => money(r.unit_cost) },
      { h: "", f: r => r.central <= r.reorder_level ? badge("reorder", "warn") : "" }], d.parts)}`;
  } else if (INVTAB === "queue") {
    const d = await GET("/api/part-requests");
    body = html`<p class="small mut">Spares reserved for engineers' jobs. Issue them to the engineer's van so the work is not delayed. SHORT lines have no stock and need procurement; they clear automatically when stock is received.</p>
    ${table([{ h: "Ticket", f: r => html`<a href="#/complaints/${r.complaint_id}">${r.ticket_no}</a>` }, { h: "Sev", f: r => sevB(r.severity) }, { h: "Unit", f: r => r.serial_no }, { h: "Part", f: r => `${r.part_no} ${r.part}` }, { h: "Qty", n: 1, f: r => r.qty_store },
      { h: "Engineer", f: r => r.engineer || html`<span class="bad">not assigned</span>` }, { h: "State", f: r => statB(r.status) }, { h: "", f: r => r.status === "Requested" && canStore ? (r.engineer ? html`<button class="sm pri" data-act="issue" data-id="${r.id}">Issue to van</button>` : html`<span class="small mut">assign engineer</span>`) : "" }], d.requests, { empty: "Nothing waiting." })}`;
  } else if (INVTAB === "vans") {
    const d = await GET("/api/stock/vans");
    body = html`${table([{ h: "Van", f: r => r.name }, { h: "Part", f: r => `${r.part_no} ${r.part}` }, { h: "Qty", n: 1, f: r => r.qty }, { h: "", f: r => canStore ? html`<button class="sm" data-act="retVan" data-loc="${r.location_id}" data-part="${r.part_no}" data-q="${r.qty}">Return to store</button>` : "" }], d.vans, { empty: "Vans are empty." })}`;
    window._vans = d;
  } else {
    const d = await GET("/api/stock/moves");
    body = table([{ h: "When", f: r => fdt(r.ts) }, { h: "Type", f: r => badge(r.move_type, r.move_type === "CONSUME" ? "warn" : r.move_type === "ADJUST" ? "bad" : "info") }, { h: "Part", f: r => `${r.part_no} ${r.part}` }, { h: "Qty", n: 1, f: r => r.qty }, { h: "From", f: r => r.from_loc || "-" }, { h: "To", f: r => r.to_loc || "-" }, { h: "Job", f: r => r.ticket_no || "" }, { h: "Lot / ref", f: r => [r.lot_no, r.ref].filter(Boolean).join(" ") }, { h: "By", f: r => r.by_user }], d.moves);
  }
  return html`<div class="head"><div><h1>Inventory</h1><div class="sub">Central store, engineer vans and what open jobs need</div></div></div>
  <div class="tabs">${tabs.map(t => html`<a data-act="invtab" data-t="${t[0]}" class="${INVTAB === t[0] ? "on" : ""}">${t[1]}</a>`)}</div>${body}`;
};
ACT.invtab = el => { INVTAB = el.dataset.t; refresh(); };
ACT.issue = async el => { await POST(`/api/part-requests/${el.dataset.id}/issue`); toast("Issued to engineer's van"); refresh(); };
ACT.receive = () => formModal("Receive stock into main store", [{ name: "part_id", label: "Part", type: "select", options: opts(LK.parts.map(p => ({ id: p.id, name: p.part_no + " " + p.name })), "", "id", "name") }, { name: "qty", label: "Quantity", type: "number", required: 1, attrs: 'min="1"' }, { name: "lot_no", label: "Supplier lot / batch" }, { name: "ref", label: "GRN / PO reference" }], "Receive", async v => { await POST("/api/stock/receive", { ...v, part_id: +v.part_id, qty: +v.qty }); toast("Stock received - any SHORT jobs re-checked"); refresh(); });
ACT.newPart = () => formModal("New part", [{ name: "part_no", label: "Part number", required: 1 }, { name: "name", label: "Description", required: 1 }, { name: "uom", label: "Unit", value: "Nos" }, { name: "unit_cost", label: "Unit cost (INR)", type: "number", value: 0 }, { name: "reorder_level", label: "Reorder level", type: "number", value: 0 }, { name: "lead_time_days", label: "Supplier lead time (days)", type: "number", value: 7 }], "Create", async v => { await POST("/api/parts", v); await reloadLookups(); refresh(); });
ACT.retVan = el => {
  const loc = LK.locations.find(l => l.id == el.dataset.loc), p = LK.parts.find(x => x.part_no === el.dataset.part);
  formModal("Return to store: " + el.dataset.part, [{ name: "qty", label: "Quantity (max " + el.dataset.q + ")", type: "number", value: el.dataset.q, required: 1, attrs: 'min="1" max="' + el.dataset.q + '"' }], "Return", async v => { await POST("/api/stock/return", { part_id: p.id, engineer_id: loc.engineer_id, qty: +v.qty }); refresh(); });
};

/* ---------- spare reconciliation ---------- */
let RP = "", RLOC = null, RSTAT = "";
PAGES.recon = async () => {
  const ps = await GET("/api/recon/periods"); RP = RP || ps.periods[0].period;
  const d = await GET("/api/recon/" + RP), p = d.period;
  const head = html`<div class="head"><div><h1>Spare reconciliation</h1><div class="sub">The store and the ground team count independently. The system compares both with its own ledger.</div></div>
    <div class="row"><select id="rp">${opts(ps.periods.map(x => ({ id: x.period, name: x.period + " (" + x.status + ")" })), RP, "id", "name")}</select></div></div>`;
  if (d.role_view === "manager") {
    const m = d.matrix.filter(x => !RSTAT || x.status === RSTAT), cnt = s => d.matrix.filter(x => x.status === s).length;
    return html`${head}<div class="kpis"><div class="kpi"><b>${cnt("Matched")}</b><span>Matched</span></div><div class="kpi bad"><b>${cnt("Variance")}</b><span>Variance</span></div><div class="kpi warn"><b>${cnt("Pending")}</b><span>Awaiting a count</span></div><div class="kpi"><b>${cnt("Resolved")}</b><span>Resolved</span></div></div>
    <div class="card"><h2>Sheets submitted</h2>${d.submissions.length ? d.submissions.map(s => html`<span class="b ok" style="margin:2px">${s.side === "STORE" ? "Store" : "Ground"}: ${s.location} (${s.by_user}, ${fdt(s.submitted_at)})</span> `) : html`<span class="mut">No sheet submitted yet.</span>`}
      ${p.status === "Open" ? html`<div class="row" style="margin-top:10px"><button data-act="rclose" class="danger">Close ${p.period} reconciliation</button><span class="small mut">Unresolved lines are carried forward in the report.</span></div>` : html`<p class="small mut">Closed ${fdt(p.closed_at)}</p>`}</div>
    <div class="row" style="margin-bottom:8px"><select id="rs">${sopts(["Variance", "Pending", "Matched", "Resolved"], RSTAT, "All lines")}</select><button data-act="rfilter">Filter</button></div>
    ${table([{ h: "Location", f: r => r.location }, { h: "Part", f: r => html`${r.part_no} ${r.part}` }, { h: "System", n: 1, f: r => r.system }, { h: "Store count", n: 1, f: r => r.store == null ? "-" : html`<span class="vcell ${r.store !== r.system ? "diff" : "same"}">${r.store}</span>` },
      { h: "Ground count", n: 1, f: r => r.loc_type === "STORE" ? html`<span class="mut">n/a</span>` : r.ground == null ? "-" : html`<span class="vcell ${r.ground !== r.system ? "diff" : "same"}">${r.ground}</span>` }, { h: "Store vs ground", n: 1, f: r => r.loc_type === "VAN" && r.store != null && r.ground != null ? (r.store - r.ground || 0) : "" },
      { h: "Status", f: r => badge(r.status, { Matched: "ok", Variance: "bad", Pending: "warn", Resolved: "info" }[r.status]) }, { h: "Remarks", f: r => [r.store_remarks && "Store: " + r.store_remarks, r.ground_remarks && "Ground: " + r.ground_remarks, r.resolution && "Resolved: " + r.resolution.note].filter(Boolean).join(" | ") },
      { h: "", f: r => p.status === "Open" && ["Variance", "Pending"].includes(r.status) && (r.store != null || r.ground != null) ? html`<button class="sm pri" data-act="rresolve" data-loc="${r.location_id}" data-part="${r.part_id}" data-sys="${r.system}" data-st="${r.store ?? ""}" data-gr="${r.ground ?? ""}" data-name="${r.location}: ${r.part_no}">Resolve</button>` : "" }], m, { empty: "No lines." })}`;
  }
  const sheets = d.sheets; RLOC = sheets.find(s => s.location_id == RLOC) ? RLOC : (sheets[0] || {}).location_id;
  const sh = sheets.find(s => s.location_id == RLOC);
  if (!sh) return html`${head}<div class="callout warn">No location assigned to you.</div>`;
  const locked = p.status !== "Open" || sh.submitted;
  return html`${head}<div class="callout">Blind count: enter what you <b>physically counted</b>. System quantities and the other side's numbers are hidden until the manager reviews them, so the two counts stay independent.</div>
  ${ME.role === "store" ? html`<div class="row" style="margin-bottom:10px"><label style="margin:0">Location</label><select id="rl">${opts(sheets.map(s => ({ id: s.location_id, name: s.location + (s.submitted ? " (submitted)" : "") })), RLOC, "id", "name")}</select></div>` : html`<h2>${sh.location}</h2>`}
  ${locked ? html`<div class="callout warn">${p.status !== "Open" ? "This period is closed." : "This sheet is submitted and locked. Ask the manager to reopen it for corrections."}</div>` : ""}
  <div class="tw"><table><thead><tr><th>Part</th><th class="n">Counted qty</th><th>Remarks</th></tr></thead><tbody>${sh.lines.map(l => html`<tr><td>${l.part_no} ${l.part}</td><td class="n"><input class="cnt" type="number" min="0" data-part="${l.part_id}" value="${l.counted == null ? "" : l.counted}" ${locked ? raw("disabled") : ""}></td><td><input data-rem="${l.part_id}" value="${l.remarks || ""}" ${locked ? raw("disabled") : ""} style="width:100%"></td></tr>`)}</tbody></table></div>
  ${!locked ? html`<div class="row end" style="margin-top:12px"><button data-act="rsave">Save draft</button><button class="pri" data-act="rsubmit">Submit sheet</button></div>` : ""}`;
};
AFTER.recon = () => { const a = $("#rp"); a.onchange = () => { RP = a.value; RLOC = null; refresh(); }; const l = $("#rl"); if (l) l.onchange = () => { RLOC = l.value; refresh(); }; };
ACT.rfilter = () => { RSTAT = $("#rs").value; refresh(); };
const collect = () => [...document.querySelectorAll("input[data-part]")].map(i => ({ part_id: +i.dataset.part, counted: i.value, remarks: (document.querySelector(`input[data-rem="${i.dataset.part}"]`) || {}).value }));
ACT.rsave = async () => { await PUT(`/api/recon/${RP}/entries`, { location_id: +RLOC, lines: collect() }); toast("Draft saved"); };
ACT.rsubmit = async () => {
  const lines = collect(), blank = lines.filter(l => l.counted === "").length;
  if (blank && !confirm(`${blank} part(s) have no count and will be treated as not counted. Submit anyway?`)) return;
  if (!confirm("Submit this sheet? It will be locked.")) return;
  await PUT(`/api/recon/${RP}/entries`, { location_id: +RLOC, lines, submit: true }); toast("Submitted"); refresh();
};
ACT.rresolve = el => {
  const st = el.dataset.st, gr = el.dataset.gr, def = gr !== "" ? gr : st;
  formModal("Resolve variance: " + el.dataset.name, [{ name: "accepted_qty", label: `Accepted quantity (system ${el.dataset.sys}, store ${st || "-"}, ground ${gr || "-"}). The ledger is adjusted to this.`, type: "number", value: def, required: 1, attrs: 'min="0"' }, { name: "note", label: "Reason (mandatory, goes in the audit trail)", type: "textarea", required: 1 }], "Adjust ledger & resolve",
    async v => { await POST(`/api/recon/${RP}/resolve`, { location_id: +el.dataset.loc, part_id: +el.dataset.part, accepted_qty: +v.accepted_qty, note: v.note }); refresh(); });
};
ACT.rclose = async () => { if (!confirm("Close this reconciliation period? Counts can no longer be edited.")) return; await POST(`/api/recon/${RP}/close`); refresh(); };

/* ---------- reports, outbox, users ---------- */
PAGES.reports = async () => {
  const d = await GET("/api/reports"), mgr = ["manager", "admin"].includes(ME.role);
  return html`<div class="head"><div><h1>Monthly reports</h1><div class="sub">Generated automatically on the 1st of every month for the month just ended. Next scheduled run: <b>${fd(d.next_run)}</b>.</div></div>
    ${mgr ? html`<div class="row"><input type="month" id="rg" max="${TODAY.slice(0, 7)}" value="${TODAY.slice(0, 7)}"><button class="pri" data-act="rgen">Generate now</button></div>` : ""}</div>
  <div class="callout">The server checks every minute and builds last month's report once it is the 1st (or catches up if it was switched off). For a server-independent schedule, add to cron: <code>5 0 1 * * cd /path/to/aftersales &amp;&amp; python3 app.py report</code></div>
  ${table([{ h: "Month", f: r => r.period }, { h: "Generated", f: r => fdt(r.generated_at) }, { h: "How", f: r => badge(r.trigger, r.trigger === "scheduled" ? "ok" : "") }, { h: "Files", f: r => r.files.map(f => html`<a target="_blank" rel="noopener" href="/reports/${f}">${f}</a><br>`) }], d.reports, { empty: "No reports yet." })}`;
};
ACT.rgen = async () => { const r = await POST("/api/reports/generate", { period: $("#rg").value }); toast("Report generated"); refresh(); };
PAGES.outbox = async () => {
  const d = await GET("/api/outbox");
  return html`<div class="head"><div><h1>Client messages</h1><div class="sub">Everything the system sends to clients (SMS / email).</div></div></div>
  ${d.demo ? html`<div class="callout warn"><b>Demo mode:</b> no SMS gateway is connected, so messages land here and verification codes are visible. In production set <code>AS_DEMO=0</code> (codes are masked here) and connect your SMS provider in <code>notify()</code>. Engineers cannot open this page.</div>` : ""}
  ${table([{ h: "When", f: r => fdt(r.ts) }, { h: "To", f: r => r.recipient }, { h: "Ticket", f: r => r.ticket_no || "" }, { h: "Message", f: r => r.message }], d.outbox)}`;
};
PAGES.users = async () => {
  const d = await GET("/api/users");
  return html`<div class="head"><div><h1>Users</h1></div><button class="pri" data-act="newUser">+ New user</button></div>
  ${table([{ h: "Name", f: r => r.name }, { h: "Username", f: r => r.username }, { h: "Role", f: r => badge(r.role, "info") }, { h: "Phone", f: r => r.phone || "" }, { h: "Active", f: r => r.active ? "Yes" : badge("disabled", "bad") },
    { h: "", f: r => html`<div class="row"><button class="sm" data-act="userPw" data-id="${r.id}">Set password</button>${r.id !== ME.id ? html`<button class="sm" data-act="userToggle" data-id="${r.id}" data-a="${r.active ? 0 : 1}">${r.active ? "Disable" : "Enable"}</button>` : ""}</div>` }], d.users)}`;
};
ACT.newUser = () => formModal("New user", [{ name: "name", label: "Full name", required: 1 }, { name: "username", label: "Username", required: 1 }, { name: "role", label: "Role", type: "select", options: sopts(["manager", "csr", "engineer", "store", "billing", "admin"]) }, { name: "password", label: "Password (min 8)", type: "password", required: 1 }, { name: "phone", label: "Phone" }, { name: "region", label: "Region (engineers)" }, { name: "skills", label: "Skills (engineers)" }], "Create", async v => { await POST("/api/users", v); await reloadLookups(); refresh(); }, true);
ACT.userPw = el => formModal("Set password", [{ name: "password", label: "New password (min 8)", type: "password", required: 1 }], "Save", async v => { await POST(`/api/users/${el.dataset.id}/password`, v); toast("Password updated; user signed out"); });
ACT.userToggle = async el => { await POST(`/api/users/${el.dataset.id}/active`, { active: el.dataset.a === "1" }); refresh(); };
