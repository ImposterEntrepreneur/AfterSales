"use strict";
/* ---------- complaints list ---------- */
let CF = { status: "open", severity: "", q: "" };
PAGES.complaints = async (id) => {
  if (id) return complaintDetail(id);
  const qs = new URLSearchParams(Object.entries(CF).filter(([, v]) => v)).toString();
  const d = await GET("/api/complaints?" + qs);
  const canLog = ["csr", "manager", "admin"].includes(ME.role);
  return html`<div class="head"><div><h1>${ME.role === "engineer" ? "My jobs" : "Complaints"}</h1><div class="sub">${d.complaints.length} shown</div></div>
    ${canLog ? html`<button class="pri" data-act="newComplaint">+ Log complaint</button>` : ""}</div>
  <div class="card"><div class="row"><input id="cq" placeholder="Search ticket, serial, customer..." value="${CF.q}" style="width:260px">
    <select id="cs">${raw(["open|Open (not resolved)", "|All", "Open|Open - unassigned", "Assigned|Assigned", "In Progress|In progress", "Awaiting Parts|Awaiting parts", "Pending Verification|Awaiting client code", "Resolved|Resolved"].map(x => { const [v, l] = x.split("|"); return `<option value="${v}" ${v === CF.status ? "selected" : ""}>${l}</option>`; }).join(""))}</select>
    <select id="cv">${sopts(["Critical", "Major", "Minor"], CF.severity, "Any severity")}</select><button data-act="cfilter">Apply</button></div></div>
  ${table([{ h: "Ticket", f: r => html`<a href="#/complaints/${r.id}">${r.ticket_no}</a> ${r.is_repeat ? badge("repeat", "warn") : ""}` }, { h: "Severity", f: r => sevB(r.severity) }, { h: "Unit", f: r => r.serial_no }, { h: "Customer / site", f: r => html`${r.customer}<div class="small mut">${r.site_name || ""}</div>` },
    { h: "Category", f: r => r.category }, { h: "Status", f: r => statB(r.status) }, { h: "Engineer", f: r => r.engineer || html`<span class="bad">unassigned</span>` }, { h: "Logged", f: r => fdt(r.created_at) }, { h: "SLA", f: r => slaChip(r) }], d.complaints, { empty: "No complaints match." })}`;
};
AFTER.complaints = () => { const q = $("#cq"); if (q) q.onkeydown = e => { if (e.key === "Enter") ACT.cfilter(); }; };
ACT.cfilter = () => { CF = { q: $("#cq").value.trim(), status: $("#cs").value, severity: $("#cv").value }; refresh(); };
ACT.newComplaint = () => {
  const cat = ["Hydraulic leak", "Electrical fault", "Controller error", "Noise/vibration", "Performance drop", "Component failure", "Other"];
  formModal("Log complaint", [
    { name: "serial_no", label: "Serial number", required: 1, attrs: 'list="sl" autocomplete="off"' }, { name: "severity", label: "Severity", type: "select", options: sopts(["Minor", "Major", "Critical"], "Minor") },
    { name: "category", label: "Category", type: "select", options: sopts(cat) }, { name: "channel", label: "Received via", type: "select", options: sopts(["Phone", "Email", "WhatsApp", "Portal", "Site visit"]) },
    { name: "reported_by_name", label: "Reported by" }, { name: "reported_by_phone", label: "Client phone (verification code goes here)", attrs: 'placeholder="defaults to customer phone"' },
    { name: "engineer_id", label: "Assign engineer now (optional)", type: "select", options: opts(LK.engineers, "", "id", "name", "- later -") },
    { name: "description", label: "Problem description", type: "textarea", required: 1 }], "Log complaint", async v => {
    const r = await POST("/api/complaints", v); toast("Complaint logged"); location.hash = "#/complaints/" + r.id;
  }, true);
  $("#modal form").insertAdjacentHTML("beforeend", `<datalist id="sl">${LK.units.map(u => `<option value="${esc(u.serial_no)}">`).join("")}</datalist>`);
};

/* ---------- complaint detail ---------- */
const FLOW = ["Open", "Assigned", "In Progress", "Pending Verification", "Resolved"];
async function complaintDetail(id) {
  const d = await GET("/api/complaints/" + id), c = d.complaint;
  const office = ["csr", "manager", "admin"].includes(ME.role), mgr = ["manager", "admin"].includes(ME.role), eng = ME.role === "engineer";
  const idx = FLOW.indexOf(c.status === "Awaiting Parts" ? "In Progress" : c.status);
  const parts = d.parts.filter(p => p.status !== "Cancelled");
  const open = c.status !== "Resolved";
  const partStatus = p => ({ Ready: html`${badge("Ready", "ok")} <span class="small mut">on engineer's van</span>`, Requested: html`${badge("Reserved", "warn")} <span class="small mut">store to issue</span>`, Short: html`${badge("SHORT", "bad")} <span class="small mut">${p.avail.available} free in store - procurement needed</span>`, Issued: html`${badge("Issued", "ok")} <span class="small mut">on van</span>`, Consumed: html`${badge("Used")}` }[p.status] || p.status);
  const actions = [];
  if (office && ["Open", "Assigned", "Awaiting Parts"].includes(c.status))
    actions.push(html`<div class="card"><h2>${c.engineer ? "Reassign engineer" : "Assign engineer"}</h2><div class="row"><select id="ae">${opts(LK.engineers, c.engineer_id, "id", "name", "Choose engineer")}</select><button class="pri" data-act="doAssign" data-id="${c.id}">Assign</button></div>
      <p class="small mut">Engineers: ${LK.engineers.map(e => `${e.name} (${e.region || "-"}, ${e.status})`).join("; ")}</p></div>`);
  if ((eng || mgr) && ["Assigned", "Awaiting Parts"].includes(c.status) && c.engineer_id)
    actions.push(html`<div class="card"><h2>Start work</h2><p class="small mut">Checking in records your time and (if allowed) your location at site.</p>
      ${parts.some(p => p.status === "Short" || p.status === "Requested") ? html`<div class="callout warn">Some spares are not yet with you. You can still check in to diagnose.</div>` : ""}
      <button class="pri" data-act="doStart" data-id="${c.id}">Check in &amp; start</button></div>`);
  if ((eng || mgr) && c.status === "In Progress")
    actions.push(html`<div class="card"><h2>Finish the job</h2>${completeForm(c, parts)}
      <hr style="border:0;border-top:1px solid var(--line);margin:12px 0"><div class="row"><span class="small mut sp">Spares not here yet?</span><button data-act="doHold" data-id="${c.id}">Put on hold - awaiting parts</button></div></div>`);
  if (c.status === "Pending Verification") {
    const cd = d.code;
    actions.push(html`<div class="card" style="border-color:#e6b86a"><h2>Client verification</h2>
      <p>A 6-digit code was sent to the client's phone <b>${cd ? cd.sent_to : ""}</b>. Ask the client for it <b>after</b> they confirm the problem is fixed. The code is never shown to the engineer.</p>
      ${cd ? html`<p class="small mut">Valid until ${fdt(cd.expires_at)} &middot; wrong attempts ${cd.attempts}/${cd.max_attempts} &middot; code is ${cd.status === "Locked" ? html`<b class="bad">LOCKED</b>` : cd.status}</p>` : ""}
      ${(eng || office) && cd && cd.status === "Active" ? html`<div class="f"><input class="codebox" id="vcode" inputmode="numeric" maxlength="6" placeholder="------" autocomplete="off"></div><button class="pri" style="width:100%" data-act="doResolve" data-id="${c.id}">Verify code &amp; resolve complaint</button>` : html`<div class="callout warn">${cd ? "Code is " + cd.status.toLowerCase() + " - generate a new one." : "No code - generate one."}</div>`}
      <div class="row" style="margin-top:10px"><button data-act="doRegen" data-id="${c.id}">Regenerate &amp; resend code</button>
      ${office ? html`<button data-act="doPhone" data-id="${c.id}">Change client phone</button>` : ""}</div></div>`);
  }
  if (mgr && c.status === "Resolved") actions.push(html`<div class="card"><button class="danger" data-act="doReopen" data-id="${c.id}">Reopen complaint</button></div>`);
  const sug = d.suggested.map(s => `${s.part_no} ${s.name}  [${s.avail.available} free in store]`);
  return html`<div class="head"><div><a href="#/complaints">&larr; Complaints</a><h1>${c.ticket_no} ${sevB(c.severity)} ${statB(c.status)} ${c.is_repeat ? badge("repeat breakdown", "warn") : ""}</h1><div class="sub">${c.category} &middot; ${slaChip(c)}</div></div></div>
  <div class="steps">${FLOW.map((s, i) => html`<div class="step ${i < idx || c.status === "Resolved" ? "done" : i === idx ? "cur" : ""}">${i === idx && c.status === "Awaiting Parts" ? "On hold (parts)" : s === "Pending Verification" ? "Client code" : s}</div>`)}</div>
  <div class="grid g21"><div>
    <div class="card"><h2>Problem</h2><p style="white-space:pre-wrap">${c.description}</p>
      <dl class="kv"><dt>Unit</dt><dd><a href="#/unit/${c.unit_id}">${c.serial_no}</a> (${c.model}), lot ${c.unit_lot || "-"}</dd><dt>Customer</dt><dd>${c.customer}</dd><dt>Site</dt><dd>${c.site_name || "-"}, ${c.site_city || ""}</dd>
      <dt>Coverage</dt><dd>${c.warranty_claim ? badge("Under warranty", "ok") : badge(c.service_type || "Chargeable")}</dd><dt>Reported by</dt><dd>${c.reported_by_name || "-"} ${c.reported_by_phone || ""} (${c.channel})</dd>
      <dt>Logged</dt><dd>${fdt(c.created_at)}</dd><dt>SLA due</dt><dd>${fdt(c.sla_due)}</dd><dt>Engineer</dt><dd>${c.engineer || "-"}</dd>
      ${c.resolution_notes ? html`<dt>Resolution</dt><dd>${c.resolution_notes}${c.root_cause ? html`<br><span class="mut">Root cause: ${c.root_cause}</span>` : ""}</dd>` : ""}
      ${c.failed_part ? html`<dt>Failed part</dt><dd>${c.failed_part} &middot; lot <b>${c.failed_part_lot || "unknown"}</b></dd>` : ""}</dl></div>
    <div class="card"><h2>Spares for this job</h2>
      ${parts.length ? table([{ h: "Part", f: p => html`${p.part_no} ${p.part}` }, { h: "Qty", n: 1, f: p => p.qty_required }, { h: "Availability", f: partStatus }, { h: "", f: p => open && ["Requested", "Short", "Ready", "Issued"].includes(p.status) ? html`<button class="sm" data-act="cancelPart" data-id="${p.id}">Remove</button>` : "" }], parts) : html`<p class="mut">No spares planned yet.</p>`}
      ${open && !eng || (eng && open) ? html`<div class="row" style="margin-top:10px"><select id="pp" style="min-width:260px"><option value="">Add spare...</option>${d.suggested.map(s => html`<option value="${s.id}">${s.part_no} ${s.name} - ${s.avail.available} in store</option>`)}<option disabled>--- other parts ---</option>${LK.parts.filter(p => !d.suggested.some(s => s.id === p.id)).map(p => html`<option value="${p.id}">${p.part_no} ${p.name}</option>`)}</select>
      <input id="pq" type="number" min="1" value="1" style="width:70px"><button data-act="addPart" data-id="${c.id}">Check &amp; add</button></div><p class="small mut">The system checks the engineer's van first, then reserves from the main store. If neither can cover it, the line is marked SHORT and shows on the dashboard for procurement.</p>` : ""}</div>
    <div class="card"><h2>History</h2><ul class="tl">${d.events.map(e => html`<li><div class="t">${fdt(e.ts)} &middot; ${e.type}${e.by_user ? " &middot; " + e.by_user : ""}</div>${e.summary}</li>`)}</ul></div>
  </div><div>${actions}</div></div>`;
}
function completeForm(c, parts) {
  const live = parts.filter(p => ["Ready", "Issued", "Requested", "Short"].includes(p.status));
  return html`<form data-form="complete" id="cf"><div class="f"><label>What was done *</label><textarea name="resolution_notes" required></textarea></div><div class="f"><label>Root cause</label><input name="root_cause"></div>
  <div class="fgrid"><div class="f"><label>Failed part (if component failure)</label><select name="failed_part_id">${opts(LK.parts.map(p => ({ id: p.id, name: p.part_no + " " + p.name })), "", "id", "name", "- none -")}</select></div>
  <div class="f"><label>Lot / batch no. printed on failed part</label><input name="failed_part_lot" placeholder="e.g. SEAL-7781"></div></div>
  ${live.length ? html`<h3>Spares actually used</h3>${live.map(p => html`<div class="row small" style="margin-bottom:4px"><span class="sp">${p.part_no} ${p.part}${["Requested", "Short"].includes(p.status) ? html` <span class="bad">(not received - cannot consume)</span>` : ""}</span><input type="number" min="0" class="cnt" data-consume="${p.id}" value="${["Ready", "Issued"].includes(p.status) ? p.qty_required : 0}" ${["Requested", "Short"].includes(p.status) ? raw("disabled") : ""}></div>`)}` : ""}
  <button class="pri" style="width:100%;margin-top:8px" data-act="doComplete" data-id="${c.id}">Work complete - send code to client</button></form>`;
}
ACT.doAssign = async el => { const v = $("#ae").value; if (!v) return toast("Choose an engineer", true); await POST(`/api/complaints/${el.dataset.id}/assign`, { engineer_id: +v }); toast("Assigned"); refresh(); };
function geo() { return new Promise(res => { if (!navigator.geolocation) return res({}); navigator.geolocation.getCurrentPosition(p => res({ lat: p.coords.latitude, lng: p.coords.longitude }), () => res({}), { timeout: 6000 }); }); }
ACT.doStart = async el => { const g = await geo(); await POST(`/api/complaints/${el.dataset.id}/start`, g); toast(g.lat ? "Checked in with location" : "Checked in (location not shared)"); refresh(); };
ACT.doHold = async el => { const r = prompt("Reason / what spare is awaited?"); if (r === null) return; await POST(`/api/complaints/${el.dataset.id}/hold`, { reason: r }); refresh(); };
ACT.addPart = async el => { const p = $("#pp").value; if (!p) return toast("Choose a part", true); const r = await POST(`/api/complaints/${el.dataset.id}/parts`, { part_id: +p, qty: +$("#pq").value }); toast({ Ready: "Available on engineer's van", Requested: "Reserved at store - awaiting issue", Short: "SHORT - not enough stock" }[r.status], r.status === "Short"); refresh(); };
ACT.cancelPart = async el => { await POST(`/api/complaint-parts/${el.dataset.id}/cancel`); refresh(); };
ACT.doComplete = async el => {
  const f = $("#cf"); if (!f.reportValidity()) return;
  const fdv = Object.fromEntries(new FormData(f)); const consumed = {}; f.querySelectorAll("[data-consume]").forEach(i => { consumed[i.dataset.consume] = +i.value; });
  if (!confirm("Mark work complete? A verification code will be sent to the client.")) return;
  await POST(`/api/complaints/${el.dataset.id}/complete`, { ...fdv, failed_part_id: fdv.failed_part_id ? +fdv.failed_part_id : null, consumed }); toast("Code sent to client"); refresh();
};
ACT.doResolve = async el => { const code = $("#vcode").value.trim(); if (!/^\d{6}$/.test(code)) return toast("Enter the 6-digit code", true); await POST(`/api/complaints/${el.dataset.id}/resolve`, { code }); toast("Verified - complaint resolved"); refresh(); };
ACT.doRegen = async el => { const r = await POST(`/api/complaints/${el.dataset.id}/regenerate-code`); toast("New code sent to " + r.code.sent_to + ". Older codes no longer work."); refresh(); };
ACT.doPhone = el => formModal("Client phone for verification", [{ name: "reported_by_phone", label: "Phone number", required: 1 }], "Save", async v => { await PUT(`/api/complaints/${el.dataset.id}/contact`, v); refresh(); });
ACT.doReopen = async el => { const r = prompt("Reason for reopening?"); if (r === null) return; await POST(`/api/complaints/${el.dataset.id}/reopen`, { reason: r }); refresh(); };

/* ---------- engineers ---------- */
PAGES.engineers = async (id) => {
  const d = await GET("/api/engineers");
  const mine = ME.role === "engineer" ? d.engineers.find(e => e.id === ME.id) : null;
  let myPanel = "";
  if (mine) {
    const jobs = await GET("/api/complaints?status=open");
    myPanel = html`<div class="card"><h2>My status: ${statB(mine.status)}</h2><div class="row">${["Available", "Travelling", "Off Duty", "On Leave"].map(s => html`<button class="sm ${s === mine.status ? "pri" : ""}" data-act="myStatus" data-s="${s}">${s}</button>`)}<button class="sm" data-act="pingLoc">Share my location</button></div>
      <p class="small mut">Last seen ${fdt(mine.last_seen)}. Status and location changes are logged so the office can see where you are.</p></div>
      <div class="card"><h2>My open jobs (${jobs.complaints.length})</h2>${table([{ h: "Ticket", f: r => html`<a href="#/complaints/${r.id}">${r.ticket_no}</a>` }, { h: "Sev", f: r => sevB(r.severity) }, { h: "Site", f: r => html`${r.customer}<div class="small mut">${r.site_name || ""}</div>` }, { h: "Status", f: r => statB(r.status) }, { h: "SLA", f: r => slaChip(r) }], jobs.complaints, { empty: "No open jobs." })}</div>`;
    const my = await GET("/api/engineers/" + ME.id);
    return html`<div class="head"><h1>My day &amp; van</h1></div>${myPanel}<div class="card"><h2>Spares on my van</h2>${table([{ h: "Part", f: r => html`${r.part_no} ${r.name}` }, { h: "Qty", n: 1, f: r => r.qty }], my.van, { empty: "Van is empty." })}</div>`;
  }
  return html`<div class="head"><div><h1>Engineers</h1><div class="sub">Live status, workload and 30-day performance</div></div></div>
  ${table([{ h: "Engineer", f: r => html`<a href="#" data-act="engDetail" data-id="${r.id}">${r.name}</a><div class="small mut">${r.skills || ""}</div>` }, { h: "Region", f: r => r.region }, { h: "Status", f: r => statB(r.status) },
    { h: "Current job", f: r => r.current_ticket ? html`<a href="#/complaints/${r.current_complaint_id}">${r.current_ticket}</a><div class="small mut">${r.current_site || ""}, ${r.current_city || ""}</div>` : "-" },
    { h: "Open jobs", n: 1, f: r => r.open_jobs }, { h: "Awaiting code", n: 1, f: r => r.pending_code }, { h: "Closed (30d)", n: 1, f: r => r.stats.closed }, { h: "Avg hrs to fix", n: 1, f: r => num(r.stats.mttr_hours) },
    { h: "SLA met", n: 1, f: r => r.stats.sla_pct == null ? "-" : r.stats.sla_pct + "%" }, { h: "First-time fix", n: 1, f: r => r.stats.ftf_pct == null ? "-" : r.stats.ftf_pct + "%" },
    { h: "Last seen", f: r => r.last_seen ? html`${fdt(r.last_seen)}${r.last_lat != null ? html` <a target="_blank" rel="noopener" href="https://www.openstreetmap.org/?mlat=${r.last_lat}&mlon=${r.last_lng}#map=14/${r.last_lat}/${r.last_lng}">map</a>` : ""}` : "-" }], d.engineers)}`;
};
ACT.myStatus = async el => { const g = await geo(); await POST("/api/engineers/me/status", { status: el.dataset.s, ...g }); refresh(); };
ACT.pingLoc = async () => { const g = await geo(); if (!g.lat) return toast("Location unavailable - allow location access in the browser", true); await POST("/api/engineers/me/ping", g); toast("Location shared"); refresh(); };
ACT.engDetail = async el => {
  const d = await GET("/api/engineers/" + el.dataset.id);
  modal("Engineer activity", html`<div class="grid g2"><div><h3>Last 30 / 90 days</h3><p class="small">Closed ${d.stats30.closed} / ${d.stats90.closed} &middot; SLA ${d.stats90.sla_pct == null ? "-" : d.stats90.sla_pct + "%"} &middot; First-time fix ${d.stats90.ftf_pct == null ? "-" : d.stats90.ftf_pct + "%"}</p>
  <h3>Van stock</h3>${table([{ h: "Part", f: r => html`${r.part_no} ${r.name}` }, { h: "Qty", n: 1, f: r => r.qty }], d.van, { empty: "Van is empty." })}</div>
  <div><h3>Activity log</h3><ul class="tl" style="max-height:340px;overflow:auto">${d.activity.map(a => html`<li><div class="t">${fdt(a.ts)} ${a.lat != null ? html`&middot; <a target="_blank" rel="noopener" href="https://www.openstreetmap.org/?mlat=${a.lat}&mlon=${a.lng}#map=15/${a.lat}/${a.lng}">location</a>` : ""}</div>${a.event} ${a.ticket_no || ""} <span class="mut">${a.note || ""}</span></li>`)}</ul></div></div>`, true);
};
