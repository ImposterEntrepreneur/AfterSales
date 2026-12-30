#!/usr/bin/env python3
"""After-sales management server (stdlib only).

  python3 app.py            start server on http://127.0.0.1:8000
  python3 app.py seed       load demo data into an empty database
  python3 app.py report [YYYY-MM]   generate the monthly report (cron-friendly, idempotent for scheduled run)
"""
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
import datetime as dt
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

import db
from db import ApiError, conn, rows, one, now, today, period_of, prev_period, check_pw, hash_pw, ROLES, DEMO_MODE
import logic
import master
import reports

STATIC = os.path.join(db.BASE, "static")
ROUTES = []
FAILS = {}  # login throttling: username -> (count, locked_until)


def route(method, pattern, roles=None):
    rx = re.compile("^" + re.sub(r"<(\w+)>", r"(?P<\1>[^/]+)", pattern) + "$")

    def deco(fn):
        ROUTES.append((method, rx, roles, fn))
        return fn
    return deco


class Req:
    def __init__(self, c, user, params, query, body, raw):
        self.c, self.user, self.p, self.q, self.body, self.raw = c, user, params, query, body, raw

    def qs(self, k, default=None):
        v = self.q.get(k)
        return v[0] if v else default


def ok(data=None):
    return {"ok": True, **(data or {})}


# ---------------------------------------------------------------- auth
@route("POST", "/api/login")
def login(r):
    un = (r.body.get("username") or "").strip().lower()
    cnt, until = FAILS.get(un, (0, 0))
    if until > time.time():
        raise ApiError("Too many failed attempts. Try again in a minute.", 429)
    u = one(r.c, "SELECT * FROM users WHERE username=? AND active=1", (un,))
    if not u or not check_pw(r.body.get("password") or "", u["pw_hash"]):
        cnt += 1
        FAILS[un] = (cnt, time.time() + 60 if cnt >= 5 else 0)
        raise ApiError("Invalid username or password", 401)
    FAILS.pop(un, None)
    tok = secrets.token_urlsafe(32)
    exp = (dt.datetime.now() + dt.timedelta(hours=12)).replace(microsecond=0).isoformat(sep=" ")
    r.c.execute("INSERT INTO sessions(token,user_id,expires_at) VALUES(?,?,?)", (tok, u["id"], exp))
    return {"ok": True, "user": pub_user(u), "_cookie": tok}


def pub_user(u):
    return {"id": u["id"], "name": u["name"], "role": u["role"], "username": u["username"]}


@route("POST", "/api/logout", roles="*")
def logout(r):
    return {"ok": True, "_cookie": ""}


@route("GET", "/api/me", roles="*")
def me(r):
    return {"user": pub_user(r.user), "demo": DEMO_MODE, "today": today()}


# ---------------------------------------------------------------- lookups / dashboard
@route("GET", "/api/lookups", roles="*")
def lookups(r):
    c = r.c
    return {"customers": rows(c, "SELECT id,name,phone,city,region FROM customers ORDER BY name"),
            "products": rows(c, "SELECT id,model,name FROM products ORDER BY model"),
            "engineers": rows(c, "SELECT u.id,u.name,e.region,e.status FROM users u JOIN engineers e ON e.user_id=u.id WHERE u.active=1 ORDER BY u.name"),
            "parts": rows(c, "SELECT id,part_no,name FROM parts ORDER BY part_no"),
            "pos": rows(c, "SELECT id,po_number,customer_id,end_date FROM purchase_orders ORDER BY po_number"),
            "units": rows(c, "SELECT id,serial_no FROM units ORDER BY serial_no"),
            "locations": rows(c, "SELECT * FROM locations ORDER BY type DESC,id"),
            "lots": [x["lot_no"] for x in rows(c, "SELECT DISTINCT lot_no FROM units WHERE lot_no IS NOT NULL ORDER BY lot_no")],
            "regions": [x["region"] for x in rows(c, "SELECT DISTINCT region FROM units WHERE region IS NOT NULL ORDER BY region")]}


@route("GET", "/api/dashboard", roles=("manager", "csr", "store", "billing"))
def dashboard(r):
    return logic.dashboard(r.c)


# ---------------------------------------------------------------- master data
@route("GET", "/api/units", roles=("manager", "csr", "store", "billing", "engineer"))
def units(r):
    f = {k: v[0] for k, v in r.q.items()}
    return {"units": master.sheet(r.c, f)}


@route("GET", "/api/units.csv", roles=("manager", "csr", "store", "billing"))
def units_csv(r):
    f = {k: v[0] for k, v in r.q.items()}
    return {"_raw": master.to_csv(master.sheet(r.c, f)).encode(), "_type": "text/csv", "_name": "master_data_%s.csv" % today()}


@route("GET", "/api/units/<id>", roles=("manager", "csr", "store", "billing", "engineer"))
def unit_get(r):
    return master.unit_detail(r.c, int(r.p["id"]))


@route("POST", "/api/units", roles=("manager",))
def unit_new(r):
    return ok({"id": master.save_unit(r.c, r.user, r.body)})


@route("PUT", "/api/units/<id>", roles=("manager",))
def unit_edit(r):
    return ok({"id": master.save_unit(r.c, r.user, r.body, int(r.p["id"]))})


@route("POST", "/api/units/<id>/commission", roles=("manager", "engineer"))
def unit_commission(r):
    master.commission(r.c, r.user, int(r.p["id"]), r.body)
    return ok()


@route("POST", "/api/units/import", roles=("manager",))
def unit_import(r):
    return ok(master.import_csv(r.c, r.user, r.body.get("csv") or ""))


# ---------------------------------------------------------------- customers / POs
@route("POST", "/api/customers", roles=("manager", "csr"))
def cust_new(r):
    d = r.body
    if not (d.get("name") or "").strip():
        raise ApiError("Name required")
    try:
        cur = r.c.execute("INSERT INTO customers(name,contact_person,phone,email,address,city,region) VALUES(?,?,?,?,?,?,?)",
                          (d["name"].strip(), d.get("contact_person"), d.get("phone"), d.get("email"), d.get("address"), d.get("city"), d.get("region")))
    except Exception:
        raise ApiError("Customer already exists")
    return ok({"id": cur.lastrowid})


@route("GET", "/api/pos", roles=("manager", "csr", "billing", "store"))
def pos(r):
    return {"pos": rows(r.c, "SELECT p.*, cu.name customer, (SELECT COUNT(*) FROM units u WHERE u.po_id=p.id AND u.status='Active') units, "
                             "(SELECT COALESCE(SUM(monthly_bill_amount),0) FROM units u WHERE u.po_id=p.id AND u.status='Active') monthly_value, "
                             "(SELECT COALESCE(SUM(amount),0) FROM bills b WHERE b.po_id=p.id AND b.status='Raised') billed, "
                             "CAST(julianday(p.end_date)-julianday(?) AS INTEGER) days_left "
                             "FROM purchase_orders p LEFT JOIN customers cu ON cu.id=p.customer_id ORDER BY p.end_date", (today(),))}


def _po_vals(d):
    for k in ("po_number", "customer_id", "start_date", "end_date"):
        if not d.get(k):
            raise ApiError("%s is required" % k)
    for k in ("start_date", "end_date", "po_date"):
        if d.get(k):
            try:
                dt.date.fromisoformat(d[k])
            except ValueError:
                raise ApiError("%s must be YYYY-MM-DD" % k)
    if d["end_date"] < d["start_date"]:
        raise ApiError("PO end date is before start date")
    try:
        val = float(d.get("po_value") or 0)
    except ValueError:
        raise ApiError("Invalid PO value")
    return (d["po_number"].strip(), int(d["customer_id"]), d.get("po_date"), d["start_date"], d["end_date"], val,
            d.get("service_type") or "AMC", d.get("billing_cycle") or "Monthly")


@route("POST", "/api/pos", roles=("manager",))
def po_new(r):
    try:
        cur = r.c.execute("INSERT INTO purchase_orders(po_number,customer_id,po_date,start_date,end_date,po_value,service_type,billing_cycle) VALUES(?,?,?,?,?,?,?,?)", _po_vals(r.body))
    except ApiError:
        raise
    except Exception:
        raise ApiError("PO number already exists")
    return ok({"id": cur.lastrowid})


@route("PUT", "/api/pos/<id>", roles=("manager",))
def po_edit(r):
    d = r.body
    st = d.get("renewal_status")
    if st not in ("Active", "Renewal Initiated", "Renewed", "Lapsed", "Closed"):
        raise ApiError("Invalid renewal status")
    v = _po_vals(d)
    r.c.execute("UPDATE purchase_orders SET po_number=?,customer_id=?,po_date=?,start_date=?,end_date=?,po_value=?,service_type=?,billing_cycle=?,"
                "renewal_status=?,renewal_notes=? WHERE id=?", v + (st, d.get("renewal_notes"), int(r.p["id"])))
    return ok()


@route("POST", "/api/pos/<id>/renew", roles=("manager",))
def po_renew(r):
    old = one(r.c, "SELECT * FROM purchase_orders WHERE id=?", (int(r.p["id"]),))
    if not old:
        raise ApiError("PO not found", 404)
    d = dict(r.body)
    d["customer_id"] = old["customer_id"]
    d.setdefault("service_type", old["service_type"])
    try:
        cur = r.c.execute("INSERT INTO purchase_orders(po_number,customer_id,po_date,start_date,end_date,po_value,service_type,billing_cycle) VALUES(?,?,?,?,?,?,?,?)", _po_vals(d))
    except ApiError:
        raise
    except Exception:
        raise ApiError("PO number already exists")
    n = r.c.execute("UPDATE units SET po_id=? WHERE po_id=? AND status='Active'", (cur.lastrowid, old["id"])).rowcount
    r.c.execute("UPDATE purchase_orders SET renewal_status='Renewed', renewed_to_po_id=? WHERE id=?", (cur.lastrowid, old["id"]))
    for u in rows(r.c, "SELECT id FROM units WHERE po_id=?", (cur.lastrowid,)):
        db.unit_event(r.c, u["id"], "PO", "Moved from PO %s to renewed PO %s" % (old["po_number"], d["po_number"]), r.user["id"])
    return ok({"id": cur.lastrowid, "units_moved": n})


# ---------------------------------------------------------------- complaints
@route("GET", "/api/complaints", roles="*")
def complaints(r):
    sql = ("SELECT c.id,c.ticket_no,c.severity,c.category,c.status,c.created_at,c.sla_due,c.is_repeat,c.engineer_id,u.serial_no,u.site_name,"
           "cu.name customer,e.name engineer FROM complaints c JOIN units u ON u.id=c.unit_id LEFT JOIN customers cu ON cu.id=c.customer_id "
           "LEFT JOIN users e ON e.id=c.engineer_id WHERE 1=1")
    a = []
    if r.user["role"] == "engineer":
        sql += " AND c.engineer_id=?"
        a.append(r.user["id"])
    st = r.qs("status")
    if st == "open":
        sql += " AND c.status!='Resolved'"
    elif st:
        sql += " AND c.status=?"
        a.append(st)
    for k, col in (("severity", "c.severity"), ("engineer", "c.engineer_id"), ("unit", "c.unit_id")):
        if r.qs(k):
            sql += " AND %s=?" % col
            a.append(r.qs(k))
    if r.qs("q"):
        sql += " AND (c.ticket_no LIKE ? OR u.serial_no LIKE ? OR cu.name LIKE ? OR c.description LIKE ?)"
        a += ["%" + r.qs("q") + "%"] * 4
    sql += " ORDER BY (c.status='Resolved'), CASE c.severity WHEN 'Critical' THEN 0 WHEN 'Major' THEN 1 ELSE 2 END, c.created_at DESC LIMIT 500"
    return {"complaints": rows(r.c, sql, a), "now": now()}


@route("POST", "/api/complaints", roles=("csr", "manager"))
def complaint_new(r):
    cid = logic.create_complaint(r.c, r.user, r.body)
    if r.body.get("engineer_id"):
        logic.assign(r.c, r.user, cid, int(r.body["engineer_id"]))
    return ok({"id": cid})


@route("GET", "/api/complaints/<id>", roles="*")
def complaint_get(r):
    c = r.c
    cid = int(r.p["id"])
    cm = one(c, "SELECT k.*, u.serial_no, u.site_name, u.site_city, u.lot_no unit_lot, u.service_type, u.warranty_end, u.product_id, p.model, "
                "cu.name customer, e.name engineer, fp.name failed_part FROM complaints k JOIN units u ON u.id=k.unit_id "
                "JOIN products p ON p.id=u.product_id LEFT JOIN customers cu ON cu.id=k.customer_id LEFT JOIN users e ON e.id=k.engineer_id "
                "LEFT JOIN parts fp ON fp.id=k.failed_part_id WHERE k.id=?", (cid,))
    if not cm:
        raise ApiError("Complaint not found", 404)
    if r.user["role"] == "engineer" and cm["engineer_id"] != r.user["id"]:
        raise ApiError("This complaint is not assigned to you", 403)
    parts = rows(c, "SELECT cp.*, pt.part_no, pt.name part FROM complaint_parts cp JOIN parts pt ON pt.id=cp.part_id WHERE cp.complaint_id=? ORDER BY cp.id", (cid,))
    for p in parts:
        p["avail"] = logic.part_availability(c, p["part_id"])
    code = one(c, "SELECT status, attempts, created_at, expires_at, sent_to FROM complaint_codes WHERE complaint_id=? ORDER BY id DESC LIMIT 1", (cid,))
    if code:
        code["sent_to"] = (code["sent_to"] or "")[:2] + "*****" + (code["sent_to"] or "")[-3:]
        code["max_attempts"] = db.CODE_MAX_ATTEMPTS
    suggested = rows(c, "SELECT pt.id, pt.part_no, pt.name FROM product_parts pp JOIN parts pt ON pt.id=pp.part_id WHERE pp.product_id=? ORDER BY pt.part_no", (cm["product_id"],))
    for s in suggested:
        s["avail"] = logic.part_availability(c, s["id"])
    events = rows(c, "SELECT e.ts, e.type, e.summary, u.name by_user FROM unit_events e LEFT JOIN users u ON u.id=e.user_id WHERE e.complaint_id=? ORDER BY e.ts, e.id", (cid,))
    return {"complaint": cm, "parts": parts, "code": code, "suggested": suggested, "events": events}


def _eng_or_office(r):
    return r.user["role"] in ("engineer", "manager", "admin")


@route("POST", "/api/complaints/<id>/assign", roles=("manager", "csr"))
def c_assign(r):
    logic.assign(r.c, r.user, int(r.p["id"]), int(r.body.get("engineer_id") or 0))
    return ok()


@route("POST", "/api/complaints/<id>/start", roles=("engineer", "manager"))
def c_start(r):
    logic.start(r.c, r.user, int(r.p["id"]), r.body.get("lat"), r.body.get("lng"))
    return ok()


@route("POST", "/api/complaints/<id>/hold", roles=("engineer", "manager"))
def c_hold(r):
    logic.hold(r.c, r.user, int(r.p["id"]), r.body.get("reason"))
    return ok()


@route("POST", "/api/complaints/<id>/parts", roles=("engineer", "manager", "csr"))
def c_part_add(r):
    st = logic.add_part_need(r.c, r.user, int(r.p["id"]), int(r.body.get("part_id") or 0), r.body.get("qty") or 0)
    return ok({"status": st})


@route("POST", "/api/complaint-parts/<id>/cancel", roles=("engineer", "manager", "csr", "store"))
def c_part_cancel(r):
    logic.cancel_part_need(r.c, r.user, int(r.p["id"]))
    return ok()


@route("POST", "/api/complaints/<id>/complete", roles=("engineer", "manager"))
def c_complete(r):
    return ok({"code": logic.complete(r.c, r.user, int(r.p["id"]), r.body)})


@route("POST", "/api/complaints/<id>/regenerate-code", roles=("engineer", "csr", "manager"))
def c_regen(r):
    cm = logic.get_complaint(r.c, int(r.p["id"]))
    logic._own(r.user, cm)
    return ok({"code": logic.generate_code(r.c, r.user, cm["id"])})


@route("POST", "/api/complaints/<id>/resolve", roles=("engineer", "csr", "manager"))
def c_resolve(r):
    logic.resolve(r.c, r.user, int(r.p["id"]), r.body.get("code"))
    return ok()


@route("POST", "/api/complaints/<id>/reopen", roles=("manager",))
def c_reopen(r):
    logic.reopen(r.c, r.user, int(r.p["id"]), r.body.get("reason"))
    return ok()


@route("PUT", "/api/complaints/<id>/contact", roles=("csr", "manager"))
def c_contact(r):
    ph = (r.body.get("reported_by_phone") or "").strip()
    if not re.fullmatch(r"[0-9+ \-]{7,15}", ph):
        raise ApiError("Enter a valid phone number")
    cm = logic.get_complaint(r.c, int(r.p["id"]))
    r.c.execute("UPDATE complaints SET reported_by_phone=? WHERE id=?", (ph, cm["id"]))
    db.unit_event(r.c, cm["unit_id"], "Contact", "Client verification phone updated for %s" % cm["ticket_no"], r.user["id"], cm["id"])
    return ok()


# ---------------------------------------------------------------- engineers
@route("GET", "/api/engineers", roles=("manager", "csr", "store", "engineer"))
def engineers(r):
    return {"engineers": logic.engineer_board(r.c)}


@route("GET", "/api/engineers/<id>", roles=("manager", "csr", "engineer"))
def engineer_get(r):
    eid = int(r.p["id"])
    if r.user["role"] == "engineer" and eid != r.user["id"]:
        raise ApiError("Not allowed", 403)
    act = rows(r.c, "SELECT a.ts, a.event, a.lat, a.lng, a.note, k.ticket_no FROM engineer_activity a LEFT JOIN complaints k ON k.id=a.complaint_id "
                    "WHERE a.engineer_id=? ORDER BY a.ts DESC, a.id DESC LIMIT 100", (eid,))
    van = rows(r.c, "SELECT pt.part_no, pt.name, s.qty FROM stock s JOIN parts pt ON pt.id=s.part_id WHERE s.location_id=? AND s.qty>0 ORDER BY pt.part_no", (db.van_loc(r.c, eid) or -1,))
    return {"activity": act, "van": van, "stats30": logic.engineer_stats(r.c, eid, db.add_days(today(), -30)),
            "stats90": logic.engineer_stats(r.c, eid, db.add_days(today(), -90))}


@route("POST", "/api/engineers/me/status", roles=("engineer",))
def eng_status(r):
    st = r.body.get("status")
    if st not in ("Available", "Off Duty", "On Leave", "Travelling"):
        raise ApiError("Invalid status")
    r.c.execute("UPDATE engineers SET status=?, last_seen=? WHERE user_id=?", (st, now(), r.user["id"]))
    logic.log_activity(r.c, r.user["id"], None, "Status", logic._num(r.body.get("lat")), logic._num(r.body.get("lng")), st)
    return ok()


@route("POST", "/api/engineers/me/ping", roles=("engineer",))
def eng_ping(r):
    logic.log_activity(r.c, r.user["id"], None, "Location", logic._num(r.body.get("lat")), logic._num(r.body.get("lng")))
    return ok()


# ---------------------------------------------------------------- inventory
@route("GET", "/api/parts", roles=("manager", "csr", "store", "engineer", "billing"))
def parts(r):
    out = rows(r.c, "SELECT * FROM parts ORDER BY part_no")
    for p in out:
        p.update(logic.part_availability(r.c, p["id"]))
        p["needed_open"] = one(r.c, "SELECT COALESCE(SUM(qty_required),0) n FROM complaint_parts WHERE part_id=? AND status IN ('Ready','Requested','Short','Issued')", (p["id"],))["n"]
        p["short"] = one(r.c, "SELECT COALESCE(SUM(qty_store),0) n FROM complaint_parts WHERE part_id=? AND status='Short'", (p["id"],))["n"]
    return {"parts": out}


@route("POST", "/api/parts", roles=("store", "manager"))
def part_new(r):
    d = r.body
    if not d.get("part_no") or not d.get("name"):
        raise ApiError("Part number and name required")
    try:
        cur = r.c.execute("INSERT INTO parts(part_no,name,uom,unit_cost,reorder_level,lead_time_days,critical) VALUES(?,?,?,?,?,?,?)",
                          (d["part_no"].strip(), d["name"].strip(), d.get("uom") or "Nos", float(d.get("unit_cost") or 0), int(d.get("reorder_level") or 0),
                           int(d.get("lead_time_days") or 7), 1 if d.get("critical") else 0))
    except ValueError:
        raise ApiError("Invalid number")
    except Exception:
        raise ApiError("Part number already exists")
    return ok({"id": cur.lastrowid})


@route("GET", "/api/part-requests", roles=("store", "manager", "csr"))
def part_requests(r):
    return {"requests": rows(r.c, "SELECT cp.id, cp.status, cp.qty_required, cp.qty_store, cp.qty_issued, cp.created_at, pt.part_no, pt.name part, k.ticket_no, k.severity, "
                                  "k.id complaint_id, e.name engineer, un.serial_no FROM complaint_parts cp JOIN parts pt ON pt.id=cp.part_id JOIN complaints k ON k.id=cp.complaint_id "
                                  "JOIN units un ON un.id=k.unit_id LEFT JOIN users e ON e.id=k.engineer_id WHERE cp.status IN ('Requested','Short') "
                                  "ORDER BY cp.status DESC, CASE k.severity WHEN 'Critical' THEN 0 WHEN 'Major' THEN 1 ELSE 2 END, cp.created_at")}


@route("POST", "/api/part-requests/<id>/issue", roles=("store", "manager"))
def part_issue(r):
    logic.issue_part(r.c, r.user, int(r.p["id"]))
    return ok()


@route("POST", "/api/stock/receive", roles=("store", "manager"))
def stock_receive(r):
    logic.receive_stock(r.c, r.user, int(r.body.get("part_id") or 0), r.body.get("qty") or 0, r.body.get("lot_no"), r.body.get("ref"))
    return ok()


@route("POST", "/api/stock/return", roles=("store", "manager"))
def stock_return(r):
    logic.return_from_van(r.c, r.user, int(r.body.get("part_id") or 0), int(r.body.get("engineer_id") or 0), r.body.get("qty") or 0)
    return ok()


@route("GET", "/api/stock/moves", roles=("store", "manager", "billing"))
def stock_moves(r):
    sql = ("SELECT m.ts, m.move_type, m.qty, m.lot_no, m.ref, pt.part_no, pt.name part, fl.name from_loc, tl.name to_loc, u.name by_user, k.ticket_no "
           "FROM stock_moves m JOIN parts pt ON pt.id=m.part_id LEFT JOIN locations fl ON fl.id=m.from_loc LEFT JOIN locations tl ON tl.id=m.to_loc "
           "LEFT JOIN users u ON u.id=m.user_id LEFT JOIN complaints k ON k.id=m.complaint_id WHERE 1=1")
    a = []
    if r.qs("part_id"):
        sql += " AND m.part_id=?"
        a.append(r.qs("part_id"))
    return {"moves": rows(r.c, sql + " ORDER BY m.id DESC LIMIT 300", a)}


@route("GET", "/api/stock/vans", roles=("store", "manager"))
def stock_vans(r):
    return {"vans": rows(r.c, "SELECT l.id location_id, l.name, pt.part_no, pt.name part, s.qty FROM stock s JOIN locations l ON l.id=s.location_id "
                              "JOIN parts pt ON pt.id=s.part_id WHERE l.type='VAN' AND s.qty>0 ORDER BY l.name, pt.part_no"),
            "engineers": rows(r.c, "SELECT l.engineer_id id, l.name FROM locations l WHERE l.type='VAN'")}


# ---------------------------------------------------------------- billing
@route("GET", "/api/bills", roles=("billing", "manager"))
def bills(r):
    p = r.qs("period") or period_of()
    b = rows(r.c, "SELECT b.*, u.serial_no, u.commissioning_status, cu.name customer, po.po_number, po.end_date po_end FROM bills b JOIN units u ON u.id=b.unit_id "
                  "LEFT JOIN customers cu ON cu.id=u.customer_id LEFT JOIN purchase_orders po ON po.id=b.po_id WHERE b.period=? "
                  "ORDER BY CASE b.status WHEN 'Blocked' THEN 0 WHEN 'Ready' THEN 1 ELSE 2 END, u.serial_no", (p,))
    return {"bills": b, "period": p}


@route("POST", "/api/bills/generate", roles=("billing", "manager"))
def bills_gen(r):
    p = r.body.get("period") or period_of()
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", p):
        raise ApiError("Period must be YYYY-MM")
    if p > period_of():
        raise ApiError("Cannot bill a future month")
    return ok(logic.generate_bills(r.c, r.user, p))


@route("POST", "/api/bills/<id>/raise", roles=("billing", "manager"))
def bill_raise(r):
    logic.raise_bill(r.c, r.user, int(r.p["id"]), r.body.get("invoice_no"))
    return ok()


# ---------------------------------------------------------------- reconciliation
def _recon_scope(r):
    """Which side(s)/locations may this user write? Counts are blind: system qty and the other side stay hidden until closed."""
    role = r.user["role"]
    if role == "store":
        return "STORE", [x["id"] for x in rows(r.c, "SELECT id FROM locations")]
    if role == "engineer":
        v = db.van_loc(r.c, r.user["id"])
        return "GROUND", [v] if v else []
    return None, []


@route("GET", "/api/recon/periods", roles=("manager", "store", "engineer"))
def recon_periods(r):
    logic.ensure_period(r.c, period_of())
    return {"periods": rows(r.c, "SELECT * FROM recon_periods ORDER BY period DESC LIMIT 24")}


@route("GET", "/api/recon/<period>", roles=("manager", "store", "engineer"))
def recon_get(r):
    p = r.p["period"]
    rp = one(r.c, "SELECT * FROM recon_periods WHERE period=?", (p,))
    if not rp:
        raise ApiError("Reconciliation period not found", 404)
    side, locs = _recon_scope(r)
    if side is None:
        mat = logic.recon_matrix(r.c, p)
        return {"period": rp, "role_view": "manager", "matrix": mat,
                "submissions": rows(r.c, "SELECT s.side, l.name location, u.name by_user, s.submitted_at FROM recon_submissions s JOIN locations l ON l.id=s.location_id "
                                         "LEFT JOIN users u ON u.id=s.user_id WHERE s.period=?", (p,))}
    ph = ",".join("?" * len(locs)) or "NULL"
    entries = {(e["location_id"], e["part_id"]): e for e in rows(r.c, "SELECT * FROM recon_entries WHERE period=? AND side=?", (p, side))}
    subs = {s["location_id"] for s in rows(r.c, "SELECT location_id FROM recon_submissions WHERE period=? AND side=?", (p, side))}
    out = []
    for l in rows(r.c, "SELECT * FROM locations WHERE id IN (%s) ORDER BY type DESC, id" % ph, locs):
        lines = []
        for pt in rows(r.c, "SELECT id, part_no, name, uom FROM parts ORDER BY part_no"):
            e = entries.get((l["id"], pt["id"]))
            lines.append({"part_id": pt["id"], "part_no": pt["part_no"], "part": pt["name"], "uom": pt["uom"],
                          "counted": e["counted_qty"] if e else None, "remarks": e["remarks"] if e else None})
        out.append({"location_id": l["id"], "location": l["name"], "type": l["type"], "submitted": l["id"] in subs, "lines": lines})
    res = rows(r.c, "SELECT * FROM recon_results WHERE period=?", (p,)) if rp["status"] == "Closed" else []
    return {"period": rp, "role_view": side, "sheets": out, "results": res}


@route("PUT", "/api/recon/<period>/entries", roles=("store", "engineer"))
def recon_put(r):
    p = r.p["period"]
    rp = one(r.c, "SELECT * FROM recon_periods WHERE period=?", (p,))
    if not rp or rp["status"] != "Open":
        raise ApiError("This reconciliation period is closed")
    side, locs = _recon_scope(r)
    loc = int(r.body.get("location_id") or 0)
    if loc not in locs:
        raise ApiError("You cannot update counts for this location", 403)
    if one(r.c, "SELECT 1 x FROM recon_submissions WHERE period=? AND side=? AND location_id=?", (p, side, loc)):
        raise ApiError("This sheet is already submitted; ask the manager to reopen it")
    for ln in r.body.get("lines") or []:
        if ln.get("counted") in (None, ""):
            continue
        try:
            q = int(ln["counted"])
        except (TypeError, ValueError):
            raise ApiError("Counts must be whole numbers")
        if q < 0:
            raise ApiError("Counts cannot be negative")
        r.c.execute("INSERT INTO recon_entries(period,side,location_id,part_id,counted_qty,remarks,user_id,updated_at) VALUES(?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(period,side,location_id,part_id) DO UPDATE SET counted_qty=excluded.counted_qty, remarks=excluded.remarks, "
                    "user_id=excluded.user_id, updated_at=excluded.updated_at", (p, side, loc, int(ln["part_id"]), q, ln.get("remarks"), r.user["id"], now()))
    if r.body.get("submit"):
        r.c.execute("INSERT OR REPLACE INTO recon_submissions(period,side,location_id,user_id,submitted_at) VALUES(?,?,?,?,?)", (p, side, loc, r.user["id"], now()))
    return ok()


@route("POST", "/api/recon/<period>/reopen-sheet", roles=("manager",))
def recon_reopen_sheet(r):
    r.c.execute("DELETE FROM recon_submissions WHERE period=? AND side=? AND location_id=?", (r.p["period"], r.body.get("side"), int(r.body.get("location_id") or 0)))
    return ok()


@route("POST", "/api/recon/<period>/resolve", roles=("manager",))
def recon_resolve(r):
    rp = one(r.c, "SELECT * FROM recon_periods WHERE period=?", (r.p["period"],))
    if not rp or rp["status"] != "Open":
        raise ApiError("Period is not open")
    logic.resolve_variance(r.c, r.user, r.p["period"], int(r.body.get("location_id")), int(r.body.get("part_id")), r.body.get("accepted_qty"), r.body.get("note"))
    return ok()


@route("POST", "/api/recon/<period>/close", roles=("manager",))
def recon_close(r):
    p = r.p["period"]
    rp = one(r.c, "SELECT * FROM recon_periods WHERE period=?", (p,))
    if not rp or rp["status"] != "Open":
        raise ApiError("Period is not open")
    mat = logic.recon_matrix(r.c, p)
    for m in mat:
        if m["status"] in ("Variance", "Pending") and not m["resolution"]:
            r.c.execute("INSERT OR IGNORE INTO recon_results(period,location_id,part_id,system_qty,store_qty,ground_qty,status,note,resolved_at) VALUES(?,?,?,?,?,?,?,?,?)",
                        (p, m["location_id"], m["part_id"], m["system"], m["store"], m["ground"], "Carried forward", "Unresolved at close", now()))
    r.c.execute("UPDATE recon_periods SET status='Closed', closed_at=?, closed_by=? WHERE period=?", (now(), r.user["id"], p))
    return ok()


# ---------------------------------------------------------------- reports / outbox / users
@route("GET", "/api/reports", roles=("manager", "billing", "store", "csr"))
def reports_list(r):
    out = rows(r.c, "SELECT * FROM reports ORDER BY period DESC")
    for x in out:
        x["files"] = json.loads(x["files"])
    return {"reports": out, "next_run": _next_first()}


def _next_first():
    t = dt.date.today()
    y, m = (t.year + (t.month // 12), t.month % 12 + 1)
    return dt.date(y, m, 1).isoformat()


@route("POST", "/api/reports/generate", roles=("manager",))
def report_gen(r):
    p = r.body.get("period") or prev_period(period_of())
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", p):
        raise ApiError("Period must be YYYY-MM")
    return ok({"files": reports.generate(r.c, p, "manual")})


@route("GET", "/api/outbox", roles=("manager", "csr"))
def outbox(r):
    return {"outbox": rows(r.c, "SELECT o.*, k.ticket_no FROM outbox o LEFT JOIN complaints k ON k.id=o.complaint_id ORDER BY o.id DESC LIMIT 100"), "demo": DEMO_MODE}


@route("GET", "/api/users", roles=())
def users(r):
    return {"users": rows(r.c, "SELECT id,username,name,role,phone,email,active FROM users ORDER BY role,name"), "roles": list(ROLES)}


@route("POST", "/api/users", roles=())
def user_new(r):
    d = r.body
    if d.get("role") not in ROLES:
        raise ApiError("Invalid role")
    pw = d.get("password") or ""
    if len(pw) < 8:
        raise ApiError("Password must be at least 8 characters")
    un = (d.get("username") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9._-]{3,30}", un) or not (d.get("name") or "").strip():
        raise ApiError("Username (3-30 letters/digits) and name are required")
    try:
        cur = r.c.execute("INSERT INTO users(username,name,role,pw_hash,phone,email) VALUES(?,?,?,?,?,?)", (un, d["name"].strip(), d["role"], hash_pw(pw), d.get("phone"), d.get("email")))
    except Exception:
        raise ApiError("Username already exists")
    if d["role"] == "engineer":
        r.c.execute("INSERT INTO engineers(user_id,region,skills) VALUES(?,?,?)", (cur.lastrowid, d.get("region"), d.get("skills")))
        r.c.execute("INSERT INTO locations(name,type,engineer_id) VALUES(?,?,?)", ("Van - " + d["name"].strip(), "VAN", cur.lastrowid))
    return ok({"id": cur.lastrowid})


@route("POST", "/api/users/<id>/active", roles=())
def user_active(r):
    if int(r.p["id"]) == r.user["id"]:
        raise ApiError("You cannot deactivate yourself")
    r.c.execute("UPDATE users SET active=? WHERE id=?", (1 if r.body.get("active") else 0, int(r.p["id"])))
    return ok()


@route("POST", "/api/users/<id>/password", roles=())
def user_pw(r):
    if len(r.body.get("password") or "") < 8:
        raise ApiError("Password must be at least 8 characters")
    r.c.execute("UPDATE users SET pw_hash=? WHERE id=?", (hash_pw(r.body["password"]), int(r.p["id"])))
    r.c.execute("DELETE FROM sessions WHERE user_id=?", (int(r.p["id"]),))
    return ok()


# ---------------------------------------------------------------- HTTP plumbing
SEC_HEADERS = {"X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "same-origin",
               "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'"}


class Handler(BaseHTTPRequestHandler):
    server_version = "AfterSales"

    def log_message(self, fmt, *a):
        if os.environ.get("AS_LOG"):
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % a))

    def _send(self, status, body, ctype, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in {**SEC_HEADERS, **(extra or {})}.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status, obj, extra=None):
        self._send(status, json.dumps(obj, default=str).encode(), "application/json", extra)

    def _user(self, c):
        ck = self.headers.get("Cookie") or ""
        m = re.search(r"(?:^|;\s*)sid=([\w\-]+)", ck)
        if not m:
            return None
        row = one(c, "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires_at>? AND u.active=1", (m.group(1), now()))
        return row

    def handle_any(self, method):
        u = urlparse(self.path)
        path = u.path
        if not path.startswith("/api/") and not path.startswith("/reports/"):
            return self.static(path) if method == "GET" else self._json(405, {"error": "Method not allowed"})
        c = conn()
        try:
            user = self._user(c)
            if path.startswith("/reports/"):
                return self.report_file(path, user)
            n = int(self.headers.get("Content-Length") or 0)
            if n > 6_000_000:
                return self._json(413, {"error": "Request too large"})
            body = {}
            if method in ("POST", "PUT") and n:
                try:
                    body = json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    return self._json(400, {"error": "Invalid JSON"})
                if not isinstance(body, dict):
                    return self._json(400, {"error": "Invalid JSON"})
            if method != "GET" and self.headers.get("X-Requested-With") != "fetch":
                return self._json(403, {"error": "Missing CSRF header"})
            for m, rx, roles, fn in ROUTES:
                mt = rx.match(path)
                if m == method and mt:
                    if roles != "*" and fn is not login:
                        if not user:
                            return self._json(401, {"error": "Please sign in"})
                        if user["role"] != "admin" and (roles is None or user["role"] not in roles):
                            return self._json(403, {"error": "Your role (%s) is not allowed to do this" % user["role"]})
                    elif roles == "*" and not user and fn is not logout:
                        return self._json(401, {"error": "Please sign in"})
                    req = Req(c, user, mt.groupdict(), parse_qs(u.query), body, None)
                    if method != "GET":
                        c.execute("BEGIN IMMEDIATE")
                    res = fn(req)
                    c.commit()
                    extra = {}
                    if isinstance(res, dict) and "_cookie" in res:
                        tok = res.pop("_cookie")
                        extra["Set-Cookie"] = "sid=%s; HttpOnly; SameSite=Strict; Path=/; Max-Age=%d" % (tok, 43200 if tok else 0)
                    if isinstance(res, dict) and "_raw" in res:
                        return self._send(200, res["_raw"], res["_type"], {"Content-Disposition": 'attachment; filename="%s"' % res["_name"]})
                    return self._json(200, res, extra)
            return self._json(404, {"error": "Not found"})
        except ApiError as e:
            c.rollback()
            return self._json(e.status, {"error": e.msg})
        except (ValueError, TypeError, KeyError) as e:
            c.rollback()
            return self._json(400, {"error": "Invalid request: %s" % e})
        except Exception as e:  # noqa
            c.rollback()
            import traceback
            traceback.print_exc()
            return self._json(500, {"error": "Server error"})
        finally:
            c.close()

    def report_file(self, path, user):
        if not user or user["role"] not in ("admin", "manager", "billing", "store", "csr"):
            return self._json(403, {"error": "Not allowed"})
        name = os.path.basename(path)
        fp = os.path.join(db.REPORT_DIR, name)
        if not re.fullmatch(r"[\w\-]+\.(html|csv)", name) or not os.path.isfile(fp):
            return self._json(404, {"error": "Not found"})
        with open(fp, "rb") as f:
            data = f.read()
        if name.endswith(".html"):
            return self._send(200, data, "text/html; charset=utf-8", {"Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})
        return self._send(200, data, "text/csv", {"Content-Disposition": 'attachment; filename="%s"' % name})

    def static(self, path):
        if path == "/":
            path = "/index.html"
        fp = os.path.realpath(os.path.join(STATIC, path.lstrip("/")))
        if not fp.startswith(STATIC + os.sep) or not os.path.isfile(fp):
            fp = os.path.join(STATIC, "index.html")
        with open(fp, "rb") as f:
            data = f.read()
        self._send(200, data, mimetypes.guess_type(fp)[0] or "application/octet-stream")

    def do_GET(self):
        self.handle_any("GET")

    def do_POST(self):
        self.handle_any("POST")

    def do_PUT(self):
        self.handle_any("PUT")


def scheduler():
    """Checks every minute; on/after the 1st it builds last month's report once (also catches up if the server was down)."""
    while True:
        try:
            c = conn()
            try:
                made = reports.run_monthly_if_due(c)
                if made:
                    print("[%s] monthly report generated: %s" % (now(), ", ".join(made)))
            finally:
                c.close()
        except Exception as e:  # noqa
            print("scheduler error:", e)
        time.sleep(60)


def main():
    db.init_db()
    args = sys.argv[1:]
    if args and args[0] == "seed":
        import seed
        return seed.seed()
    if args and args[0] == "report":
        c = conn()
        if len(args) > 1:
            print("\n".join(reports.generate(c, args[1], "manual")))
        else:
            made = reports.run_monthly_if_due(c)
            print("Generated: " + ", ".join(made) if made else "Nothing due (last month's report already exists).")
        c.commit()
        return
    if args and args[0] == "passwd":
        c = conn()
        c.execute("UPDATE users SET pw_hash=? WHERE username=?", (hash_pw(args[2]), args[1]))
        c.commit()
        return print("Password updated.")
    host = os.environ.get("AS_HOST", "127.0.0.1")
    port = int(os.environ.get("AS_PORT", "8000"))
    threading.Thread(target=scheduler, daemon=True).start()
    srv = ThreadingHTTPServer((host, port), Handler)
    print("After-sales app on http://%s:%d  (demo mode: %s)" % (host, port, DEMO_MODE))
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
