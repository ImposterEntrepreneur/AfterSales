"""Master data sheet: one row per serial-numbered unit, joined to every downstream movement."""
import csv
import io
import datetime as dt
from db import ApiError, now, today, add_days, add_months, period_of, rows, one, unit_event, csv_safe

SHEET_SQL = """
SELECT u.id, u.serial_no, p.model, p.name product_name, u.lot_no, u.mfg_date,
  cu.name customer, u.site_name, u.site_city, u.region,
  po.po_number, po.start_date po_start, po.end_date po_end, po.renewal_status po_status, po.po_value,
  u.invoice_no, u.dispatch_date, u.install_date,
  u.commissioning_status, u.commissioned_date, cb.name commissioned_by,
  u.warranty_start, u.warranty_end, u.service_type, u.monthly_bill_amount, u.criticality, u.sla_hours,
  u.last_pm_date, u.next_pm_due, u.status, u.remarks,
  u.customer_id, u.po_id, u.product_id,
  (SELECT COUNT(*) FROM complaints c WHERE c.unit_id=u.id AND c.status!='Resolved') open_complaints,
  (SELECT COUNT(*) FROM complaints c WHERE c.unit_id=u.id) total_breakdowns,
  (SELECT COUNT(*) FROM complaints c WHERE c.unit_id=u.id AND c.created_at>=?) breakdowns_90d,
  (SELECT MAX(c.created_at) FROM complaints c WHERE c.unit_id=u.id) last_breakdown,
  (SELECT COALESCE(SUM(m.qty*pt.unit_cost),0) FROM stock_moves m JOIN complaints c ON c.id=m.complaint_id
     JOIN parts pt ON pt.id=m.part_id WHERE c.unit_id=u.id AND m.move_type='CONSUME') spares_cost,
  (SELECT b.status FROM bills b WHERE b.unit_id=u.id AND b.period=?) bill_status,
  (SELECT b.block_reason FROM bills b WHERE b.unit_id=u.id AND b.period=?) bill_block_reason,
  (SELECT MAX(b.period) FROM bills b WHERE b.unit_id=u.id AND b.status='Raised') last_billed_period,
  (SELECT COALESCE(SUM(b.amount),0) FROM bills b WHERE b.unit_id=u.id AND b.status='Raised') billed_to_date
FROM units u
JOIN products p ON p.id=u.product_id
LEFT JOIN customers cu ON cu.id=u.customer_id
LEFT JOIN purchase_orders po ON po.id=u.po_id
LEFT JOIN users cb ON cb.id=u.commissioned_by
"""


def derive(r):
    t = today()
    r["warranty_status"] = ("In warranty" if r["warranty_end"] and r["warranty_end"] >= t else
                            "Expired" if r["warranty_end"] else "-")
    r["po_days_left"] = ((dt.date.fromisoformat(r["po_end"]) - dt.date.fromisoformat(t)).days if r["po_end"] else None)
    r["pm_overdue"] = bool(r["next_pm_due"] and r["next_pm_due"] < t and r["status"] == "Active")
    r["repeat_flag"] = r["breakdowns_90d"] >= 2
    r["days_since_dispatch"] = ((dt.date.fromisoformat(t) - dt.date.fromisoformat(r["dispatch_date"])).days
                                if r["dispatch_date"] and r["commissioning_status"] != "Commissioned" else None)
    return r


def sheet(c, filters=None):
    f = filters or {}
    sql = SHEET_SQL + " WHERE 1=1"
    args = [add_days(today(), -90), period_of(), period_of()]
    def like(col, key):
        nonlocal sql
        if f.get(key):
            sql += " AND %s=?" % col
            args.append(f[key])
    like("cu.name", "customer"); like("u.commissioning_status", "commissioning"); like("u.service_type", "service_type")
    like("u.region", "region"); like("u.status", "status"); like("p.model", "model"); like("u.lot_no", "lot")
    if f.get("q"):
        sql += " AND (u.serial_no LIKE ? OR po.po_number LIKE ? OR cu.name LIKE ? OR u.site_name LIKE ? OR u.invoice_no LIKE ?)"
        args += ["%" + f["q"] + "%"] * 5
    if f.get("po_expiring"):
        sql += " AND po.end_date<=?"
        args.append(add_days(today(), int(f["po_expiring"])))
    if f.get("flag") == "open":
        sql += " AND (SELECT COUNT(*) FROM complaints c WHERE c.unit_id=u.id AND c.status!='Resolved')>0"
    sql += " ORDER BY u.serial_no"
    return [derive(r) for r in rows(c, sql, args)]


def unit_detail(c, uid):
    r = one(c, "SELECT * FROM (" + SHEET_SQL + ") WHERE id=?", (add_days(today(), -90), period_of(), period_of(), uid))
    if not r:
        raise ApiError("Unit not found", 404)
    derive(r)
    events = rows(c, "SELECT e.ts, e.type, e.summary, u.name by_user FROM unit_events e LEFT JOIN users u ON u.id=e.user_id "
                     "WHERE e.unit_id=? ORDER BY e.ts DESC, e.id DESC LIMIT 200", (uid,))
    complaints = rows(c, "SELECT c.id, c.ticket_no, c.severity, c.category, c.status, c.created_at, c.resolved_at, e.name engineer, "
                         "pt.name failed_part, c.failed_part_lot FROM complaints c LEFT JOIN users e ON e.id=c.engineer_id "
                         "LEFT JOIN parts pt ON pt.id=c.failed_part_id WHERE c.unit_id=? ORDER BY c.created_at DESC", (uid,))
    bills = rows(c, "SELECT period, amount, status, block_reason, invoice_no FROM bills WHERE unit_id=? ORDER BY period DESC LIMIT 12", (uid,))
    spares = rows(c, "SELECT m.ts, pt.part_no, pt.name, m.qty, pt.unit_cost*m.qty cost, k.ticket_no FROM stock_moves m JOIN complaints k ON k.id=m.complaint_id "
                     "JOIN parts pt ON pt.id=m.part_id WHERE k.unit_id=? AND m.move_type='CONSUME' ORDER BY m.ts DESC", (uid,))
    return {"unit": r, "events": events, "complaints": complaints, "bills": bills, "spares": spares}


EDITABLE = ["serial_no", "product_id", "lot_no", "mfg_date", "customer_id", "po_id", "site_name", "site_city", "region",
            "invoice_no", "dispatch_date", "install_date", "warranty_start", "warranty_end", "service_type",
            "monthly_bill_amount", "criticality", "sla_hours", "last_pm_date", "next_pm_due", "status", "remarks"]
DATES = ("mfg_date", "dispatch_date", "install_date", "warranty_start", "warranty_end", "last_pm_date", "next_pm_due")


def _clean(d):
    out = {}
    for k in EDITABLE:
        if k in d:
            v = d[k]
            if isinstance(v, str):
                v = v.strip()
            if v == "":
                v = None
            if k in DATES and v:
                try:
                    dt.date.fromisoformat(v)
                except ValueError:
                    raise ApiError("%s must be YYYY-MM-DD" % k)
            if k in ("monthly_bill_amount",):
                try:
                    v = float(v or 0)
                except ValueError:
                    raise ApiError("Invalid monthly amount")
            if k in ("sla_hours", "product_id", "customer_id", "po_id") and v is not None:
                try:
                    v = int(v)
                except ValueError:
                    raise ApiError("Invalid %s" % k)
            out[k] = v
    return out


def save_unit(c, user, d, uid=None):
    v = _clean(d)
    if uid is None:
        if not v.get("serial_no") or not v.get("product_id"):
            raise ApiError("Serial number and product are required")
        v.setdefault("service_type", "Warranty")
        cols = list(v) + ["created_at"]
        try:
            cur = c.execute("INSERT INTO units(%s) VALUES(%s)" % (",".join(cols), ",".join("?" * len(cols))), list(v.values()) + [now()])
        except Exception as e:
            if "UNIQUE" in str(e):
                raise ApiError("Serial number already exists")
            raise
        uid = cur.lastrowid
        unit_event(c, uid, "Master", "Unit created in master data", user["id"])
        return uid
    old = one(c, "SELECT * FROM units WHERE id=?", (uid,))
    if not old:
        raise ApiError("Unit not found", 404)
    diffs = []
    for k, nv in v.items():
        if (old[k] if old[k] != "" else None) != nv:
            diffs.append("%s: %s -> %s" % (k, old[k], nv))
    if v:
        try:
            c.execute("UPDATE units SET %s WHERE id=?" % ",".join("%s=?" % k for k in v), list(v.values()) + [uid])
        except Exception as e:
            if "UNIQUE" in str(e):
                raise ApiError("Serial number already exists")
            raise
    if diffs:
        unit_event(c, uid, "Master", "Edited - " + "; ".join(diffs)[:400], user["id"])
    return uid


def commission(c, user, uid, d):
    u = one(c, "SELECT u.*, p.warranty_months, p.pm_interval_days FROM units u JOIN products p ON p.id=u.product_id WHERE u.id=?", (uid,))
    if not u:
        raise ApiError("Unit not found", 404)
    status = d.get("commissioning_status")
    if status not in ("Pending", "Scheduled", "Commissioned", "Failed"):
        raise ApiError("Invalid commissioning status")
    cdate = d.get("commissioned_date") or today()
    if status == "Commissioned":
        wstart = u["warranty_start"] or cdate
        wend = u["warranty_end"] or add_months(wstart, u["warranty_months"] or 12)
        c.execute("UPDATE units SET commissioning_status=?, commissioned_date=?, commissioned_by=?, install_date=COALESCE(install_date,?), "
                  "warranty_start=?, warranty_end=?, last_pm_date=COALESCE(last_pm_date,?), next_pm_due=COALESCE(next_pm_due,?) WHERE id=?",
                  (status, cdate, user["id"], cdate, wstart, wend, cdate, add_days(cdate, u["pm_interval_days"] or 90), uid))
    else:
        c.execute("UPDATE units SET commissioning_status=?, commissioned_date=NULL WHERE id=?", (status, uid))
    unit_event(c, uid, "Commissioning", "Commissioning status -> %s. %s" % (status, d.get("note") or ""), user["id"])


def import_csv(c, user, text):
    rd = csv.DictReader(io.StringIO(text))
    if not rd.fieldnames or "serial_no" not in rd.fieldnames:
        raise ApiError("CSV must have a header row containing serial_no")
    ok, errs = 0, []
    for i, row in enumerate(rd, start=2):
        row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
        try:
            if not row.get("serial_no"):
                raise ApiError("serial_no missing")
            p = one(c, "SELECT id FROM products WHERE model=?", (row.get("model"),))
            if not p:
                raise ApiError("unknown product model '%s'" % row.get("model"))
            data = {k: row[k] for k in EDITABLE if k in row and k not in ("product_id", "customer_id", "po_id")}
            data["product_id"] = p["id"]
            if row.get("customer"):
                cu = one(c, "SELECT id FROM customers WHERE name=?", (row["customer"],))
                if not cu:
                    cur = c.execute("INSERT INTO customers(name) VALUES(?)", (row["customer"],))
                    cu = {"id": cur.lastrowid}
                data["customer_id"] = cu["id"]
            if row.get("po_number"):
                po = one(c, "SELECT id FROM purchase_orders WHERE po_number=?", (row["po_number"],))
                if not po:
                    raise ApiError("PO '%s' not found - create it under POs first" % row["po_number"])
                data["po_id"] = po["id"]
            ex = one(c, "SELECT id FROM units WHERE serial_no=?", (row["serial_no"],))
            save_unit(c, user, data, ex["id"] if ex else None)
            ok += 1
        except ApiError as e:
            errs.append("Row %d (%s): %s" % (i, row.get("serial_no", "?"), e.msg))
    return {"imported": ok, "errors": errs}


CSV_COLS = ["serial_no", "model", "lot_no", "mfg_date", "customer", "site_name", "site_city", "region", "po_number", "po_start", "po_end",
            "po_status", "invoice_no", "dispatch_date", "install_date", "commissioning_status", "commissioned_date", "commissioned_by",
            "warranty_start", "warranty_end", "warranty_status", "service_type", "monthly_bill_amount", "bill_status", "last_billed_period",
            "billed_to_date", "criticality", "sla_hours", "open_complaints", "total_breakdowns", "breakdowns_90d", "last_breakdown",
            "spares_cost", "last_pm_date", "next_pm_due", "status", "remarks"]


def to_csv(data):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_COLS)
    for r in data:
        w.writerow([csv_safe(r.get(k)) for k in CSV_COLS])
    return buf.getvalue()
