"""Business rules: complaints, verification codes, spare planning, billing, reconciliation, dashboard."""
import hashlib
import hmac
import secrets
import datetime as dt
from db import (ApiError, now, today, add_days, add_months, period_of, prev_period, period_bounds,
                rows, one, unit_event, notify, qty_at, move, central_loc, van_loc, secret,
                CODE_TTL_HOURS, CODE_MAX_ATTEMPTS, CODE_REGEN_COOLDOWN_SEC, SEVERITIES)

SLA_FACTOR = {"Critical": 0.5, "Major": 0.75, "Minor": 1.0}
OPEN_STATES = ("Open", "Assigned", "In Progress", "Awaiting Parts", "Pending Verification")


# ====================== Complaints ======================

def _unit(c, unit_ref):
    u = one(c, "SELECT * FROM units WHERE id=? OR serial_no=?", (unit_ref if str(unit_ref).isdigit() else -1, str(unit_ref)))
    if not u:
        raise ApiError("Unit / serial number not found: %s" % unit_ref, 404)
    return u


def get_complaint(c, cid):
    r = one(c, "SELECT * FROM complaints WHERE id=?", (cid,))
    if not r:
        raise ApiError("Complaint not found", 404)
    return r


def create_complaint(c, user, d):
    u = _unit(c, d.get("serial_no") or d.get("unit_id"))
    sev = d.get("severity") or "Minor"
    if sev not in SEVERITIES:
        raise ApiError("Invalid severity")
    desc = (d.get("description") or "").strip()
    if not desc:
        raise ApiError("Description is required")
    cust = one(c, "SELECT * FROM customers WHERE id=?", (u["customer_id"],)) or {}
    phone = (d.get("reported_by_phone") or cust.get("phone") or "").strip()
    created = now()
    sla_hours = (u["sla_hours"] or 48) * SLA_FACTOR[sev]
    sla_due = (dt.datetime.fromisoformat(created) + dt.timedelta(hours=sla_hours)).isoformat(sep=" ")
    prior = one(c, "SELECT COUNT(*) n FROM complaints WHERE unit_id=? AND created_at>=?",
                (u["id"], add_days(today(), -90)))["n"]
    warranty = 1 if (u["warranty_end"] and u["warranty_end"] >= today()) else 0
    cur = c.execute(
        "INSERT INTO complaints(unit_id,customer_id,reported_by_name,reported_by_phone,channel,severity,category,"
        "description,status,created_by,created_at,sla_due,is_repeat,warranty_claim) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (u["id"], u["customer_id"], d.get("reported_by_name") or cust.get("contact_person"), phone,
         d.get("channel") or "Phone", sev, d.get("category") or "Other", desc, "Open", user["id"], created,
         sla_due, 1 if prior else 0, warranty))
    cid = cur.lastrowid
    ticket = "CMP-%s-%05d" % (created[:4], cid)
    c.execute("UPDATE complaints SET ticket_no=? WHERE id=?", (ticket, cid))
    unit_event(c, u["id"], "Complaint", "%s logged (%s, %s)%s" % (ticket, sev, d.get("category") or "Other",
               " - REPEAT within 90 days" if prior else ""), user["id"], cid)
    notify(c, phone, "Your complaint %s for unit %s is registered. You will receive a verification code "
           "when the engineer completes the job." % (ticket, u["serial_no"]), cid)
    return cid


def assign(c, user, cid, engineer_id):
    cm = get_complaint(c, cid)
    if cm["status"] not in ("Open", "Assigned", "Awaiting Parts"):
        raise ApiError("Cannot (re)assign a complaint that is %s" % cm["status"])
    eng = one(c, "SELECT u.id,u.name FROM users u JOIN engineers e ON e.user_id=u.id WHERE u.id=? AND u.active=1", (engineer_id,))
    if not eng:
        raise ApiError("Engineer not found")
    if cm["engineer_id"] and cm["engineer_id"] != eng["id"]:
        if one(c, "SELECT 1 x FROM complaint_parts WHERE complaint_id=? AND qty_issued>0 AND status IN ('Issued','Ready')", (cid,)):
            raise ApiError("Spares were already issued to the current engineer's van. Return/transfer them before reassigning.")
    status = "Assigned" if cm["status"] == "Open" else cm["status"]
    c.execute("UPDATE complaints SET engineer_id=?, assigned_at=?, status=? WHERE id=?", (eng["id"], now(), status, cid))
    log_activity(c, eng["id"], cid, "Assigned", note="by %s" % user["name"])
    unit_event(c, cm["unit_id"], "Assignment", "%s assigned to %s" % (cm["ticket_no"], eng["name"]), user["id"], cid)
    for r in rows(c, "SELECT id FROM complaint_parts WHERE complaint_id=? AND status IN ('Ready','Requested','Short') AND qty_issued=0", (cid,)):
        plan_row(c, r["id"])
    notify(c, cm["reported_by_phone"], "Engineer %s has been assigned to complaint %s." % (eng["name"], cm["ticket_no"]), cid)


def log_activity(c, eng_id, cid, event, lat=None, lng=None, note=None):
    c.execute("INSERT INTO engineer_activity(engineer_id,complaint_id,ts,event,lat,lng,note) VALUES(?,?,?,?,?,?,?)",
              (eng_id, cid, now(), event, lat, lng, note))
    if lat is not None and lng is not None:
        c.execute("UPDATE engineers SET last_lat=?, last_lng=?, last_seen=? WHERE user_id=?", (lat, lng, now(), eng_id))
    else:
        c.execute("UPDATE engineers SET last_seen=? WHERE user_id=?", (now(), eng_id))


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        raise ApiError("Invalid coordinates")


def _own(user, cm):
    if user["role"] == "engineer" and cm["engineer_id"] != user["id"]:
        raise ApiError("This complaint is not assigned to you", 403)


def start(c, user, cid, lat=None, lng=None):
    cm = get_complaint(c, cid)
    _own(user, cm)
    if cm["status"] not in ("Assigned", "Awaiting Parts"):
        raise ApiError("Complaint is %s; it must be Assigned to start work" % cm["status"])
    if not cm["engineer_id"]:
        raise ApiError("Assign an engineer first")
    c.execute("UPDATE complaints SET status='In Progress', started_at=COALESCE(started_at,?) WHERE id=?", (now(), cid))
    c.execute("UPDATE engineers SET status='On Job', current_complaint_id=? WHERE user_id=?", (cid, cm["engineer_id"]))
    log_activity(c, cm["engineer_id"], cid, "Check-in", _num(lat), _num(lng), cm["ticket_no"])
    unit_event(c, cm["unit_id"], "Site visit", "Engineer checked in for %s" % cm["ticket_no"], user["id"], cid)


def hold(c, user, cid, reason):
    cm = get_complaint(c, cid)
    _own(user, cm)
    if cm["status"] != "In Progress":
        raise ApiError("Only an In Progress job can be put on hold")
    c.execute("UPDATE complaints SET status='Awaiting Parts', hold_count=hold_count+1 WHERE id=?", (cid,))
    c.execute("UPDATE engineers SET status='Available', current_complaint_id=NULL WHERE user_id=?", (cm["engineer_id"],))
    log_activity(c, cm["engineer_id"], cid, "Check-out", note="Awaiting parts: %s" % (reason or ""))
    unit_event(c, cm["unit_id"], "Hold", "%s on hold - awaiting parts. %s" % (cm["ticket_no"], reason or ""), user["id"], cid)


def complete(c, user, cid, d):
    """Engineer finishes the work. Complaint moves to Pending Verification and a code is sent to the CLIENT.
    It cannot be Resolved without that code."""
    cm = get_complaint(c, cid)
    _own(user, cm)
    if cm["status"] != "In Progress":
        raise ApiError("Complaint must be In Progress (currently %s)" % cm["status"])
    notes = (d.get("resolution_notes") or "").strip()
    if not notes:
        raise ApiError("Resolution notes are required")
    van = van_loc(c, cm["engineer_id"])
    consumed = {int(k): int(v) for k, v in (d.get("consumed") or {}).items()}
    for r in rows(c, "SELECT * FROM complaint_parts WHERE complaint_id=? AND status IN ('Ready','Requested','Short','Issued')", (cid,)):
        q = consumed.get(r["id"], r["qty_required"] if r["status"] in ("Ready", "Issued") else 0)
        if q < 0 or q > r["qty_required"] * 3:
            raise ApiError("Invalid consumed quantity")
        if q > 0:
            move(c, r["part_id"], van, None, q, "CONSUME", user["id"], cid, ref=cm["ticket_no"])
        c.execute("UPDATE complaint_parts SET qty_consumed=?, status=? WHERE id=?",
                  (q, "Consumed" if q > 0 else "Cancelled", r["id"]))
    for x in d.get("extra") or []:
        q = int(x.get("qty") or 0)
        if q > 0:
            move(c, int(x["part_id"]), van, None, q, "CONSUME", user["id"], cid, ref=cm["ticket_no"])
            c.execute("INSERT INTO complaint_parts(complaint_id,part_id,qty_required,qty_consumed,status,requested_by,created_at) "
                      "VALUES(?,?,?,?,?,?,?)", (cid, int(x["part_id"]), q, q, "Consumed", user["id"], now()))
    fp = d.get("failed_part_id") or None
    c.execute("UPDATE complaints SET status='Pending Verification', completed_at=?, resolution_notes=?, root_cause=?, "
              "failed_part_id=COALESCE(?,failed_part_id), failed_part_lot=COALESCE(?,failed_part_lot) WHERE id=?",
              (now(), notes, d.get("root_cause"), fp, (d.get("failed_part_lot") or "").strip() or None, cid))
    c.execute("UPDATE engineers SET status='Available', current_complaint_id=NULL WHERE user_id=?", (cm["engineer_id"],))
    log_activity(c, cm["engineer_id"], cid, "Check-out", note="Work complete - awaiting client code")
    unit_event(c, cm["unit_id"], "Work done", "%s work completed; verification code sent to client" % cm["ticket_no"], user["id"], cid)
    for pid in {r["part_id"] for r in rows(c, "SELECT part_id FROM complaint_parts WHERE complaint_id=?", (cid,))}:
        retry_short(c, pid)
    return generate_code(c, user, cid, first=True)


# ----- verification ("regenerative") code -----

def _code_hash(cid, code, salt):
    return hmac.new(secret(), ("%s:%s:%s" % (cid, code, salt)).encode(), hashlib.sha256).hexdigest()


def generate_code(c, user, cid, first=False):
    """Create a fresh 6-digit code, invalidate older ones, send to the client's number on file.
    The plaintext is never stored or returned to the caller; only a keyed hash is kept."""
    cm = get_complaint(c, cid)
    if cm["status"] != "Pending Verification":
        raise ApiError("A code can only be generated once the work is marked complete")
    last = one(c, "SELECT created_at FROM complaint_codes WHERE complaint_id=? ORDER BY id DESC LIMIT 1", (cid,))
    if last and not first:
        wait = CODE_REGEN_COOLDOWN_SEC - (dt.datetime.now() - dt.datetime.fromisoformat(last["created_at"])).total_seconds()
        if wait > 0:
            raise ApiError("Please wait %d s before regenerating the code" % (int(wait) + 1), 429)
    phone = cm["reported_by_phone"]
    if not phone:
        raise ApiError("No client phone number on file for this complaint. Ask the office to add one.")
    c.execute("UPDATE complaint_codes SET status='Superseded' WHERE complaint_id=? AND status IN ('Active','Locked')", (cid,))
    code = "%06d" % secrets.randbelow(1000000)
    salt = secrets.token_hex(8)
    exp = (dt.datetime.now() + dt.timedelta(hours=CODE_TTL_HOURS)).replace(microsecond=0).isoformat(sep=" ")
    c.execute("INSERT INTO complaint_codes(complaint_id,code_hash,salt,created_at,expires_at,generated_by,sent_to) VALUES(?,?,?,?,?,?,?)",
              (cid, _code_hash(cid, code, salt), salt, now(), exp, user["id"], phone))
    notify(c, phone, "Verification code for complaint %s: %s. Share it with the engineer ONLY after you are satisfied "
           "the problem is fixed. Valid %d hours." % (cm["ticket_no"], code, CODE_TTL_HOURS), cid, sensitive=code)
    unit_event(c, cm["unit_id"], "Code", "Verification code %s for %s" % ("sent" if first else "regenerated", cm["ticket_no"]), user["id"], cid)
    return {"sent_to": phone[:2] + "*" * max(0, len(phone) - 5) + phone[-3:], "expires_at": exp}


def resolve(c, user, cid, code):
    cm = get_complaint(c, cid)
    _own(user, cm)
    if cm["status"] != "Pending Verification":
        raise ApiError("Complaint is %s; only complaints Pending Verification can be resolved" % cm["status"])
    code = (code or "").strip()
    row = one(c, "SELECT * FROM complaint_codes WHERE complaint_id=? ORDER BY id DESC LIMIT 1", (cid,))
    if not row or row["status"] == "Superseded":
        raise ApiError("No active code. Regenerate a code for the client.")
    if row["status"] == "Locked" or row["attempts"] >= CODE_MAX_ATTEMPTS:
        raise ApiError("Too many wrong attempts - code locked. Regenerate a new code for the client.", 423)
    if row["expires_at"] < now():
        c.execute("UPDATE complaint_codes SET status='Superseded' WHERE id=?", (row["id"],))
        raise ApiError("Code expired. Regenerate a new code for the client.")
    if not (code.isdigit() and len(code) == 6) or not hmac.compare_digest(_code_hash(cid, code, row["salt"]), row["code_hash"]):
        att = row["attempts"] + 1
        c.execute("UPDATE complaint_codes SET attempts=?, status=? WHERE id=?",
                  (att, "Locked" if att >= CODE_MAX_ATTEMPTS else "Active", row["id"]))
        unit_event(c, cm["unit_id"], "Code", "Wrong verification code entered for %s (attempt %d)" % (cm["ticket_no"], att), user["id"], cid)
        left = CODE_MAX_ATTEMPTS - att
        c.commit()  # persist attempt count even though we raise
        raise ApiError("Incorrect code. %s" % ("%d attempt(s) left." % left if left else "Code locked - regenerate."), 403)
    c.execute("UPDATE complaint_codes SET status='Used' WHERE id=?", (row["id"],))
    c.execute("UPDATE complaints SET status='Resolved', resolved_at=? WHERE id=?", (now(), cid))
    log_activity(c, cm["engineer_id"], cid, "Resolved", note="Client verified")
    unit_event(c, cm["unit_id"], "Resolved", "%s resolved - client code verified" % cm["ticket_no"], user["id"], cid)
    notify(c, cm["reported_by_phone"], "Complaint %s is closed. Thank you." % cm["ticket_no"], cid)


def reopen(c, user, cid, reason):
    cm = get_complaint(c, cid)
    if cm["status"] != "Resolved":
        raise ApiError("Only resolved complaints can be reopened")
    c.execute("UPDATE complaints SET status='Assigned', reopen_count=reopen_count+1, resolved_at=NULL, completed_at=NULL WHERE id=?", (cid,))
    unit_event(c, cm["unit_id"], "Reopened", "%s reopened. %s" % (cm["ticket_no"], reason or ""), user["id"], cid)


# ====================== Spare planning ======================

def _earmarked_van(c, eng_id, part_id, exclude):
    r = one(c, "SELECT COALESCE(SUM(p.qty_van+p.qty_issued),0) n FROM complaint_parts p JOIN complaints k ON k.id=p.complaint_id "
               "WHERE k.engineer_id=? AND p.part_id=? AND p.status IN ('Ready','Requested','Issued') AND p.id!=?",
            (eng_id, part_id, exclude))
    return r["n"]


def _reserved_central(c, part_id, exclude):
    r = one(c, "SELECT COALESCE(SUM(qty_store-qty_issued),0) n FROM complaint_parts WHERE part_id=? AND status='Requested' AND id!=?",
            (part_id, exclude))
    return r["n"]


def part_availability(c, part_id):
    cen = central_loc(c)
    qty = qty_at(c, part_id, cen)
    res = _reserved_central(c, part_id, -1)
    vans = one(c, "SELECT COALESCE(SUM(s.qty),0) n FROM stock s JOIN locations l ON l.id=s.location_id WHERE s.part_id=? AND l.type='VAN'", (part_id,))["n"]
    return {"central": qty, "reserved": res, "available": qty - res, "in_vans": vans}


def plan_row(c, row_id):
    """Decide how a required spare will be sourced: engineer's van first, else reserve at central store, else Short."""
    r = one(c, "SELECT p.*, k.engineer_id FROM complaint_parts p JOIN complaints k ON k.id=p.complaint_id WHERE p.id=?", (row_id,))
    van_free = 0
    if r["engineer_id"]:
        vl = van_loc(c, r["engineer_id"])
        if vl:
            van_free = max(0, qty_at(c, r["part_id"], vl) - _earmarked_van(c, r["engineer_id"], r["part_id"], row_id))
    qv = min(r["qty_required"], van_free)
    qs = r["qty_required"] - qv
    free_c = qty_at(c, r["part_id"], central_loc(c)) - _reserved_central(c, r["part_id"], row_id)
    status = "Ready" if qs == 0 else ("Requested" if qs <= free_c else "Short")
    c.execute("UPDATE complaint_parts SET qty_van=?, qty_store=?, status=? WHERE id=?", (qv, qs, status, row_id))
    return status


def retry_short(c, part_id):
    for r in rows(c, "SELECT id FROM complaint_parts WHERE part_id=? AND status='Short' ORDER BY created_at, id", (part_id,)):
        plan_row(c, r["id"])


def add_part_need(c, user, cid, part_id, qty):
    cm = get_complaint(c, cid)
    if cm["status"] not in ("Open", "Assigned", "In Progress", "Awaiting Parts"):
        raise ApiError("Parts cannot be added once the work is complete")
    _own(user, cm)
    qty = int(qty)
    if qty <= 0:
        raise ApiError("Quantity must be positive")
    p = one(c, "SELECT * FROM parts WHERE id=?", (part_id,))
    if not p:
        raise ApiError("Part not found", 404)
    cur = c.execute("INSERT INTO complaint_parts(complaint_id,part_id,qty_required,status,requested_by,created_at) VALUES(?,?,?,?,?,?)",
                    (cid, part_id, qty, "Requested", user["id"], now()))
    st = plan_row(c, cur.lastrowid)
    unit_event(c, cm["unit_id"], "Spares", "%s: %d x %s needed - %s" % (cm["ticket_no"], qty, p["name"],
               {"Ready": "available on engineer van", "Requested": "reserved at store, awaiting issue",
                "Short": "SHORT - not enough stock, procurement needed"}[st]), user["id"], cid)
    return st


def cancel_part_need(c, user, row_id):
    r = one(c, "SELECT * FROM complaint_parts WHERE id=?", (row_id,))
    if not r or r["status"] in ("Consumed", "Cancelled"):
        raise ApiError("Nothing to cancel")
    c.execute("UPDATE complaint_parts SET status='Cancelled' WHERE id=?", (row_id,))
    retry_short(c, r["part_id"])


def issue_part(c, user, row_id):
    r = one(c, "SELECT p.*, k.engineer_id, k.ticket_no, k.unit_id, k.status cstatus FROM complaint_parts p JOIN complaints k ON k.id=p.complaint_id WHERE p.id=?", (row_id,))
    if not r:
        raise ApiError("Request not found", 404)
    if r["status"] != "Requested":
        raise ApiError("This request is %s - nothing to issue" % r["status"])
    if not r["engineer_id"]:
        raise ApiError("No engineer assigned yet - cannot issue")
    van = van_loc(c, r["engineer_id"])
    n = r["qty_store"] - r["qty_issued"]
    move(c, r["part_id"], central_loc(c), van, n, "ISSUE", user["id"], r["complaint_id"], ref=r["ticket_no"])
    c.execute("UPDATE complaint_parts SET qty_issued=qty_store, status='Issued' WHERE id=?", (row_id,))
    unit_event(c, r["unit_id"], "Spares", "%s: %d x part issued to engineer van" % (r["ticket_no"], n), user["id"], r["complaint_id"])
    if r["cstatus"] == "Awaiting Parts" and not one(c, "SELECT 1 x FROM complaint_parts WHERE complaint_id=? AND status IN ('Requested','Short')", (r["complaint_id"],)):
        c.execute("UPDATE complaints SET status='Assigned' WHERE id=?", (r["complaint_id"],))
        unit_event(c, r["unit_id"], "Spares", "%s: all spares ready - engineer can resume" % r["ticket_no"], user["id"], r["complaint_id"])


def receive_stock(c, user, part_id, qty, lot_no=None, ref=None):
    move(c, part_id, None, central_loc(c), qty, "RECEIPT", user["id"], lot_no=lot_no, ref=ref)
    retry_short(c, part_id)


def return_from_van(c, user, part_id, eng_id, qty):
    move(c, part_id, van_loc(c, eng_id), central_loc(c), qty, "RETURN", user["id"])
    retry_short(c, part_id)


# ====================== Billing ======================

def generate_bills(c, user, period):
    start_d, end_d = period_bounds(period)
    out = {"ready": 0, "blocked": 0, "skipped": 0}
    po_running = {}
    for r in rows(c, "SELECT po_id, COALESCE(SUM(amount),0) t FROM bills WHERE status='Raised' AND period!=? GROUP BY po_id", (period,)):
        po_running[r["po_id"]] = r["t"]
    units = rows(c, "SELECT * FROM units WHERE status!='Decommissioned' ORDER BY id")
    for u in units:
        if u["service_type"] in ("Warranty", None, ""):
            out["skipped"] += 1
            continue
        existing = one(c, "SELECT * FROM bills WHERE unit_id=? AND period=?", (u["id"], period))
        if existing and existing["status"] == "Raised":
            po_running[existing["po_id"]] = po_running.get(existing["po_id"], 0) + existing["amount"]
            continue
        po = one(c, "SELECT * FROM purchase_orders WHERE id=?", (u["po_id"],)) if u["po_id"] else None
        amt = u["monthly_bill_amount"] or 0
        reason = None
        if not po:
            reason = "No PO linked to this unit"
        elif po["renewal_status"] in ("Lapsed", "Closed"):
            reason = "PO %s is %s" % (po["po_number"], po["renewal_status"])
        elif po["end_date"] < start_d:
            reason = "PO %s expired on %s" % (po["po_number"], po["end_date"])
        elif po["start_date"] > end_d:
            reason = "PO %s not effective until %s" % (po["po_number"], po["start_date"])
        elif u["commissioning_status"] != "Commissioned":
            reason = "Unit not commissioned (%s)" % u["commissioning_status"]
        elif u["commissioned_date"] and u["commissioned_date"] > end_d:
            reason = "Commissioned after period end"
        elif amt <= 0:
            reason = "No monthly rate set on unit"
        elif po["po_value"] and po_running.get(po["id"], 0) + amt > po["po_value"] + 0.001:
            reason = "PO value exhausted (%.0f of %.0f)" % (po_running.get(po["id"], 0), po["po_value"])
        status = "Blocked" if reason else "Ready"
        if not reason:
            po_running[po["id"]] = po_running.get(po["id"], 0) + amt
        c.execute("INSERT INTO bills(unit_id,po_id,period,amount,status,block_reason,generated_at) VALUES(?,?,?,?,?,?,?) "
                  "ON CONFLICT(unit_id,period) DO UPDATE SET po_id=excluded.po_id, amount=excluded.amount, status=excluded.status, "
                  "block_reason=excluded.block_reason, generated_at=excluded.generated_at",
                  (u["id"], u["po_id"], period, amt, status, reason, now()))
        out["ready" if status == "Ready" else "blocked"] += 1
    return out


def raise_bill(c, user, bill_id, invoice_no):
    b = one(c, "SELECT * FROM bills WHERE id=?", (bill_id,))
    if not b:
        raise ApiError("Bill not found", 404)
    if b["status"] != "Ready":
        raise ApiError("Only Ready bills can be raised (this one is %s)" % b["status"])
    inv = (invoice_no or "").strip()
    if not inv:
        raise ApiError("Invoice number required")
    c.execute("UPDATE bills SET status='Raised', invoice_no=?, raised_at=?, raised_by=? WHERE id=?", (inv, now(), user["id"], bill_id))
    unit_event(c, b["unit_id"], "Billing", "Bill for %s raised (%s) INR %.0f" % (b["period"], inv, b["amount"]), user["id"])


# ====================== Reconciliation ======================

def ensure_period(c, period):
    if not one(c, "SELECT 1 x FROM recon_periods WHERE period=?", (period,)):
        c.execute("INSERT INTO recon_periods(period,opened_at) VALUES(?,?)", (period, now()))


def recon_matrix(c, period):
    """Full manager view: per (location, part) system vs store vs ground."""
    locs = rows(c, "SELECT * FROM locations ORDER BY type DESC, id")
    parts = rows(c, "SELECT id, part_no, name FROM parts ORDER BY part_no")
    ent = {}
    for e in rows(c, "SELECT * FROM recon_entries WHERE period=?", (period,)):
        ent[(e["side"], e["location_id"], e["part_id"])] = e
    sub = {(s["side"], s["location_id"]) for s in rows(c, "SELECT * FROM recon_submissions WHERE period=?", (period,))}
    res = {(r["location_id"], r["part_id"]): r for r in rows(c, "SELECT * FROM recon_results WHERE period=?", (period,))}
    out = []
    for l in locs:
        for p in parts:
            sysq = qty_at(c, p["id"], l["id"])
            s = ent.get(("STORE", l["id"], p["id"]))
            g = ent.get(("GROUND", l["id"], p["id"])) if l["type"] == "VAN" else None
            if not s and not g and sysq == 0 and (l["id"], p["id"]) not in res:
                continue
            row = {"location_id": l["id"], "location": l["name"], "loc_type": l["type"], "part_id": p["id"],
                   "part_no": p["part_no"], "part": p["name"], "system": sysq,
                   "store": s["counted_qty"] if s else None, "ground": g["counted_qty"] if g else None,
                   "store_remarks": s["remarks"] if s else None, "ground_remarks": g["remarks"] if g else None,
                   "store_submitted": ("STORE", l["id"]) in sub, "ground_submitted": ("GROUND", l["id"]) in sub}
            row["resolution"] = res.get((l["id"], p["id"]))
            need = [row["store"]] + ([row["ground"]] if l["type"] == "VAN" else [])
            if any(v is None for v in need):
                row["status"] = "Pending"
            else:
                vals = need + [sysq]
                row["status"] = "Matched" if len(set(vals)) == 1 else "Variance"
            if row["resolution"] and row["status"] != "Matched":
                row["status"] = "Resolved"
            out.append(row)
    return out


def resolve_variance(c, user, period, loc_id, part_id, accepted_qty, note):
    accepted_qty = int(accepted_qty)
    if accepted_qty < 0:
        raise ApiError("Accepted quantity cannot be negative")
    if not (note or "").strip():
        raise ApiError("A reason/note is required to resolve a variance")
    sysq = qty_at(c, part_id, loc_id)
    s = one(c, "SELECT counted_qty FROM recon_entries WHERE period=? AND side='STORE' AND location_id=? AND part_id=?", (period, loc_id, part_id))
    g = one(c, "SELECT counted_qty FROM recon_entries WHERE period=? AND side='GROUND' AND location_id=? AND part_id=?", (period, loc_id, part_id))
    delta = accepted_qty - sysq
    if delta > 0:
        move(c, part_id, None, loc_id, delta, "ADJUST", user["id"], ref="Recon %s: %s" % (period, note))
    elif delta < 0:
        move(c, part_id, loc_id, None, -delta, "ADJUST", user["id"], ref="Recon %s: %s" % (period, note))
    c.execute("INSERT INTO recon_results(period,location_id,part_id,system_qty,store_qty,ground_qty,status,accepted_qty,note,resolved_by,resolved_at) "
              "VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(period,location_id,part_id) DO UPDATE SET accepted_qty=excluded.accepted_qty, "
              "note=excluded.note, resolved_by=excluded.resolved_by, resolved_at=excluded.resolved_at, status=excluded.status",
              (period, loc_id, part_id, sysq, s["counted_qty"] if s else None, g["counted_qty"] if g else None, "Resolved",
               accepted_qty, note, user["id"], now()))
    retry_short(c, part_id)


# ====================== Dashboard ======================

def dashboard(c):
    t = today()
    d90, d30, d180 = add_days(t, -90), add_days(t, -30), add_days(t, -180)
    k = {}
    k["open_complaints"] = one(c, "SELECT COUNT(*) n FROM complaints WHERE status!='Resolved'")["n"]
    k["critical_open"] = one(c, "SELECT COUNT(*) n FROM complaints WHERE status!='Resolved' AND severity='Critical'")["n"]
    k["sla_breached"] = one(c, "SELECT COUNT(*) n FROM complaints WHERE status!='Resolved' AND sla_due<?", (now(),))["n"]
    k["awaiting_parts"] = one(c, "SELECT COUNT(*) n FROM complaints WHERE status='Awaiting Parts'")["n"]
    k["pending_verification"] = one(c, "SELECT COUNT(*) n FROM complaints WHERE status='Pending Verification'")["n"]
    m = one(c, "SELECT AVG((julianday(resolved_at)-julianday(created_at))*24) h FROM complaints WHERE status='Resolved' AND resolved_at>=?", (d30,))
    k["mttr_hours_30d"] = round(m["h"], 1) if m and m["h"] is not None else None
    k["units_total"] = one(c, "SELECT COUNT(*) n FROM units WHERE status!='Decommissioned'")["n"]
    k["units_uncommissioned"] = one(c, "SELECT COUNT(*) n FROM units WHERE status!='Decommissioned' AND commissioning_status!='Commissioned'")["n"]
    cur = period_of()
    k["bills_blocked"] = one(c, "SELECT COUNT(*) n FROM bills WHERE period=? AND status='Blocked'", (cur,))["n"]
    k["bills_ready"] = one(c, "SELECT COUNT(*) n FROM bills WHERE period=? AND status='Ready'", (cur,))["n"]
    k["po_expiring_30"] = one(c, "SELECT COUNT(*) n FROM purchase_orders WHERE end_date BETWEEN ? AND ? AND renewal_status NOT IN ('Renewed','Closed')", (t, add_days(t, 30)))["n"]
    k["po_expired_active"] = one(c, "SELECT COUNT(DISTINCT p.id) n FROM purchase_orders p JOIN units u ON u.po_id=p.id AND u.status='Active' WHERE p.end_date<? AND p.renewal_status NOT IN ('Renewed','Closed')", (t,))["n"]
    k["parts_short"] = one(c, "SELECT COUNT(*) n FROM complaint_parts WHERE status='Short'")["n"]
    k["below_reorder"] = len(below_reorder(c))

    trend = []
    p = cur
    for _ in range(6):
        a, b = period_bounds(p)
        trend.append({"period": p,
                      "logged": one(c, "SELECT COUNT(*) n FROM complaints WHERE substr(created_at,1,7)=?", (p,))["n"],
                      "resolved": one(c, "SELECT COUNT(*) n FROM complaints WHERE substr(resolved_at,1,7)=?", (p,))["n"]})
        p = prev_period(p)
    trend.reverse()

    sel = ("SELECT c.id, c.unit_id, c.ticket_no, c.severity, c.category, c.status, c.created_at, c.sla_due, u.serial_no, cu.name customer, "
           "e.name engineer FROM complaints c JOIN units u ON u.id=c.unit_id LEFT JOIN customers cu ON cu.id=c.customer_id "
           "LEFT JOIN users e ON e.id=c.engineer_id ")
    major = rows(c, sel + "WHERE c.severity IN ('Major','Critical') AND (c.status!='Resolved' OR c.created_at>=?) "
                 "ORDER BY (c.status='Resolved'), CASE c.severity WHEN 'Critical' THEN 0 ELSE 1 END, c.created_at DESC LIMIT 12", (d30,))
    repeat_units = rows(c, "SELECT u.id unit_id, u.serial_no, p.model, cu.name customer, COUNT(*) n, MAX(c.created_at) last_at, "
                           "GROUP_CONCAT(DISTINCT c.category) cats, SUM(c.severity IN ('Major','Critical')) major_n, "
                           "MIN(c.created_at) first_at FROM complaints c JOIN units u ON u.id=c.unit_id "
                           "JOIN products p ON p.id=u.product_id LEFT JOIN customers cu ON cu.id=u.customer_id "
                           "WHERE c.created_at>=? GROUP BY u.id HAVING n>=2 ORDER BY n DESC, last_at DESC LIMIT 12", (d90,))
    part_lots = rows(c, "SELECT pt.id part_id, pt.part_no, pt.name, c.failed_part_lot lot, COUNT(*) n, COUNT(DISTINCT c.unit_id) units, "
                        "COUNT(DISTINCT c.customer_id) customers, MIN(c.created_at) first_at, MAX(c.created_at) last_at "
                        "FROM complaints c JOIN parts pt ON pt.id=c.failed_part_id WHERE c.failed_part_lot IS NOT NULL AND c.failed_part_lot!='' "
                        "AND c.created_at>=? GROUP BY pt.id, c.failed_part_lot HAVING n>=2 ORDER BY n DESC, last_at DESC LIMIT 12", (d180,))
    prod_lots = rows(c, "SELECT u.lot_no, p.model, c.category, COUNT(*) n, COUNT(DISTINCT u.id) units, "
                        "(SELECT COUNT(*) FROM units u2 WHERE u2.lot_no=u.lot_no AND u2.product_id=u.product_id) lot_size "
                        "FROM complaints c JOIN units u ON u.id=c.unit_id JOIN products p ON p.id=u.product_id "
                        "WHERE u.lot_no IS NOT NULL AND c.created_at>=? GROUP BY u.lot_no, u.product_id, c.category HAVING units>=2 "
                        "ORDER BY units*1.0/lot_size DESC, n DESC LIMIT 12", (d180,))
    po_exp = po_expiry(c, 90)
    short = rows(c, "SELECT pt.part_no, pt.name, SUM(cp.qty_store) needed, COUNT(DISTINCT cp.complaint_id) complaints, pt.lead_time_days "
                    "FROM complaint_parts cp JOIN parts pt ON pt.id=cp.part_id WHERE cp.status='Short' GROUP BY pt.id ORDER BY needed DESC")
    cat = rows(c, "SELECT category, COUNT(*) n FROM complaints WHERE created_at>=? GROUP BY category ORDER BY n DESC", (d90,))
    return {"kpis": k, "trend": trend, "major": major, "repeat_units": repeat_units, "part_lots": part_lots,
            "prod_lots": prod_lots, "po_expiry": po_exp, "shortages": short, "below_reorder": below_reorder(c), "by_category": cat,
            "engineers": engineer_board(c)}


def po_expiry(c, horizon=90):
    t = today()
    out = rows(c, "SELECT p.id, p.po_number, p.end_date, p.renewal_status, p.po_value, cu.name customer, "
                  "(SELECT COUNT(*) FROM units u WHERE u.po_id=p.id AND u.status='Active') units, "
                  "(SELECT COALESCE(SUM(monthly_bill_amount),0) FROM units u WHERE u.po_id=p.id AND u.status='Active') monthly_value "
                  "FROM purchase_orders p LEFT JOIN customers cu ON cu.id=p.customer_id "
                  "WHERE p.end_date<=? AND p.renewal_status NOT IN ('Renewed','Closed') ORDER BY p.end_date", (add_days(t, horizon),))
    for r in out:
        r["days_left"] = (dt.date.fromisoformat(r["end_date"]) - dt.date.fromisoformat(t)).days
    return out


def below_reorder(c):
    cen = central_loc(c)
    return rows(c, "SELECT pt.id, pt.part_no, pt.name, pt.reorder_level, COALESCE(s.qty,0) qty, pt.lead_time_days "
                   "FROM parts pt LEFT JOIN stock s ON s.part_id=pt.id AND s.location_id=? "
                   "WHERE pt.reorder_level>0 AND COALESCE(s.qty,0)<=pt.reorder_level ORDER BY COALESCE(s.qty,0)-pt.reorder_level", (cen,))


def engineer_stats(c, eng_id, since):
    r = one(c, "SELECT COUNT(*) closed, AVG((julianday(resolved_at)-julianday(assigned_at))*24) mttr, "
               "SUM(resolved_at<=sla_due) in_sla, SUM(hold_count=0 AND reopen_count=0) ftf FROM complaints "
               "WHERE engineer_id=? AND status='Resolved' AND resolved_at>=?", (eng_id, since))
    n = r["closed"] or 0
    return {"closed": n, "mttr_hours": round(r["mttr"], 1) if r["mttr"] is not None else None,
            "sla_pct": round(100.0 * (r["in_sla"] or 0) / n) if n else None,
            "ftf_pct": round(100.0 * (r["ftf"] or 0) / n) if n else None}


def engineer_board(c):
    out = rows(c, "SELECT u.id, u.name, u.phone, e.region, e.skills, e.status, e.last_lat, e.last_lng, e.last_seen, e.current_complaint_id, "
                  "k.ticket_no current_ticket, un.site_name current_site, un.site_city current_city, "
                  "(SELECT COUNT(*) FROM complaints x WHERE x.engineer_id=u.id AND x.status IN ('Assigned','In Progress','Awaiting Parts')) open_jobs, "
                  "(SELECT COUNT(*) FROM complaints x WHERE x.engineer_id=u.id AND x.status='Pending Verification') pending_code "
                  "FROM users u JOIN engineers e ON e.user_id=u.id LEFT JOIN complaints k ON k.id=e.current_complaint_id "
                  "LEFT JOIN units un ON un.id=k.unit_id WHERE u.active=1 ORDER BY u.name")
    since = add_days(today(), -30)
    for e in out:
        e["stats"] = engineer_stats(c, e["id"], since)
    return out
