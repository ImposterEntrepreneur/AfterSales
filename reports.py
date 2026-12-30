"""Monthly management report (auto-generated on the 1st for the month just ended)."""
import csv
import io
import json
import os
import html as H
import datetime as dt
from db import (REPORT_DIR, rows, one, now, today, add_days, period_of, prev_period, period_bounds, csv_safe)
import logic


def _money(v):
    return "INR {:,.0f}".format(v or 0)


def _tbl(headers, data):
    if not data:
        return "<p class='muted'>Nothing to report.</p>"
    h = "".join("<th>%s</th>" % H.escape(x) for x in headers)
    b = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % H.escape("" if v is None else str(v)) for v in r) for r in data)
    return "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>" % (h, b)


def build(c, period):
    a, b = period_bounds(period)
    b_end = b + " 23:59:59"
    sec = []
    # ---- complaints
    tot = one(c, "SELECT COUNT(*) n FROM complaints WHERE created_at BETWEEN ? AND ?", (a, b_end))["n"]
    res = one(c, "SELECT COUNT(*) n, AVG((julianday(resolved_at)-julianday(created_at))*24) h, SUM(resolved_at<=sla_due) ok "
                 "FROM complaints WHERE resolved_at BETWEEN ? AND ?", (a, b_end))
    backlog = one(c, "SELECT COUNT(*) n FROM complaints WHERE status!='Resolved'")["n"]
    sev = rows(c, "SELECT severity, COUNT(*) n FROM complaints WHERE created_at BETWEEN ? AND ? GROUP BY severity", (a, b_end))
    cat = rows(c, "SELECT category, COUNT(*) n FROM complaints WHERE created_at BETWEEN ? AND ? GROUP BY category ORDER BY n DESC", (a, b_end))
    sla_pct = round(100.0 * (res["ok"] or 0) / res["n"]) if res["n"] else None
    kp = [("Complaints logged", tot), ("Complaints resolved", res["n"]),
          ("Avg time to resolve (h)", round(res["h"], 1) if res["h"] else "-"),
          ("Resolved within SLA", "%s%%" % sla_pct if sla_pct is not None else "-"), ("Open backlog today", backlog)]
    sec.append(("1. Complaints", "<div class='kpis'>%s</div>" % "".join(
        "<div class='k'><b>%s</b><span>%s</span></div>" % (H.escape(str(v)), H.escape(k)) for k, v in kp) +
        "<h3>By severity</h3>" + _tbl(["Severity", "Count"], [(r["severity"], r["n"]) for r in sev]) +
        "<h3>By category</h3>" + _tbl(["Category", "Count"], [(r["category"], r["n"]) for r in cat])))
    # ---- repeat breakdowns & lots
    rep = rows(c, "SELECT u.serial_no, p.model, cu.name customer, COUNT(*) n, GROUP_CONCAT(DISTINCT c.category) cats FROM complaints c "
                  "JOIN units u ON u.id=c.unit_id JOIN products p ON p.id=u.product_id LEFT JOIN customers cu ON cu.id=u.customer_id "
                  "WHERE c.created_at BETWEEN ? AND ? GROUP BY u.id HAVING n>=2 ORDER BY n DESC", (a, b_end))
    lots = rows(c, "SELECT pt.part_no, pt.name, c.failed_part_lot lot, COUNT(*) n, COUNT(DISTINCT c.unit_id) units FROM complaints c "
                   "JOIN parts pt ON pt.id=c.failed_part_id WHERE c.failed_part_lot!='' AND c.created_at BETWEEN ? AND ? "
                   "GROUP BY pt.id, c.failed_part_lot HAVING n>=2 ORDER BY n DESC", (a, b_end))
    sec.append(("2. Repeated breakdowns and lot-wise part issues",
                "<h3>Units with 2+ breakdowns in the month</h3>" + _tbl(["Serial", "Model", "Customer", "Breakdowns", "Categories"],
                [(r["serial_no"], r["model"], r["customer"], r["n"], r["cats"]) for r in rep]) +
                "<h3>Part lots failing repeatedly</h3>" + _tbl(["Part no", "Part", "Lot", "Failures", "Units"],
                [(r["part_no"], r["name"], r["lot"], r["n"], r["units"]) for r in lots])))
    # ---- engineers
    eng = []
    for e in rows(c, "SELECT u.id, u.name FROM users u JOIN engineers g ON g.user_id=u.id ORDER BY u.name"):
        r = one(c, "SELECT COUNT(*) closed, AVG((julianday(resolved_at)-julianday(assigned_at))*24) mttr, SUM(resolved_at<=sla_due) ok, "
                   "SUM(hold_count=0 AND reopen_count=0) ftf FROM complaints WHERE engineer_id=? AND resolved_at BETWEEN ? AND ?", (e["id"], a, b_end))
        n = r["closed"] or 0
        eng.append((e["name"], n, round(r["mttr"], 1) if r["mttr"] else "-",
                    "%d%%" % round(100.0 * (r["ok"] or 0) / n) if n else "-", "%d%%" % round(100.0 * (r["ftf"] or 0) / n) if n else "-"))
    sec.append(("3. Engineer performance", _tbl(["Engineer", "Jobs closed", "Avg hrs (assign to resolve)", "Within SLA", "First-time fix"], eng)))
    # ---- inventory
    cons = rows(c, "SELECT pt.part_no, pt.name, SUM(m.qty) q, SUM(m.qty*pt.unit_cost) cost FROM stock_moves m JOIN parts pt ON pt.id=m.part_id "
                   "WHERE m.move_type='CONSUME' AND m.ts BETWEEN ? AND ? GROUP BY pt.id ORDER BY cost DESC", (a, b_end))
    rec = rows(c, "SELECT pt.part_no, pt.name, SUM(m.qty) q FROM stock_moves m JOIN parts pt ON pt.id=m.part_id "
                  "WHERE m.move_type='RECEIPT' AND m.ts BETWEEN ? AND ? GROUP BY pt.id", (a, b_end))
    short = rows(c, "SELECT pt.part_no, pt.name, SUM(cp.qty_store) q FROM complaint_parts cp JOIN parts pt ON pt.id=cp.part_id WHERE cp.status='Short' GROUP BY pt.id")
    low = logic.below_reorder(c)
    sec.append(("4. Spares and inventory",
                "<h3>Consumption</h3>" + _tbl(["Part no", "Part", "Qty", "Cost"], [(r["part_no"], r["name"], r["q"], _money(r["cost"])) for r in cons]) +
                "<h3>Receipts</h3>" + _tbl(["Part no", "Part", "Qty"], [(r["part_no"], r["name"], r["q"]) for r in rec]) +
                "<h3>Open shortages blocking jobs (as of report time)</h3>" + _tbl(["Part no", "Part", "Qty short"], [(r["part_no"], r["name"], r["q"]) for r in short]) +
                "<h3>At or below reorder level</h3>" + _tbl(["Part no", "Part", "On hand", "Reorder level"], [(r["part_no"], r["name"], r["qty"], r["reorder_level"]) for r in low])))
    # ---- reconciliation
    rp = one(c, "SELECT * FROM recon_periods WHERE period=?", (period,))
    mat = logic.recon_matrix(c, period) if rp else []
    cnt = {s: sum(1 for m in mat if m["status"] == s) for s in ("Matched", "Variance", "Pending", "Resolved")}
    var = [(m["location"], m["part_no"], m["part"], m["system"], m["store"], m["ground"], m["status"]) for m in mat if m["status"] in ("Variance", "Pending")]
    sec.append(("5. Spare reconciliation (store vs ground vs system)",
                ("<p>Period status: <b>%s</b>. Matched %d, Resolved %d, Variance %d, Awaiting a count %d.</p>" %
                 (rp["status"] if rp else "not started", cnt["Matched"], cnt["Resolved"], cnt["Variance"], cnt["Pending"])) +
                _tbl(["Location", "Part no", "Part", "System", "Store count", "Ground count", "Status"], var)))
    # ---- billing
    bl = rows(c, "SELECT status, COUNT(*) n, COALESCE(SUM(amount),0) amt FROM bills WHERE period=? GROUP BY status", (period,))
    blocked = rows(c, "SELECT u.serial_no, cu.name customer, b.amount, b.block_reason FROM bills b JOIN units u ON u.id=b.unit_id "
                      "LEFT JOIN customers cu ON cu.id=u.customer_id WHERE b.period=? AND b.status!='Raised' ORDER BY b.status DESC, u.serial_no", (period,))
    sec.append(("6. Monthly billing (checked against PO)",
                _tbl(["Status", "Bills", "Amount"], [(r["status"], r["n"], _money(r["amt"])) for r in bl]) +
                "<h3>Not yet raised</h3>" + _tbl(["Serial", "Customer", "Amount", "Status / reason"], [(r["serial_no"], r["customer"], _money(r["amount"]), r["block_reason"] or "Ready - not raised") for r in blocked])))
    # ---- PO
    po = logic.po_expiry(c, 90)
    sec.append(("7. PO expiry and renewals (next 90 days + already expired)",
                _tbl(["PO", "Customer", "Ends", "Days left", "Renewal status", "Units", "Monthly value"],
                     [(r["po_number"], r["customer"], r["end_date"], r["days_left"], r["renewal_status"], r["units"], _money(r["monthly_value"])) for r in po])))
    unc = rows(c, "SELECT u.serial_no, cu.name customer, u.dispatch_date, u.commissioning_status FROM units u LEFT JOIN customers cu ON cu.id=u.customer_id "
                  "WHERE u.commissioning_status!='Commissioned' AND u.status='Active' AND u.dispatch_date<=? ORDER BY u.dispatch_date", (add_days(b, -30),))
    sec.append(("8. Commissioning pending for more than 30 days after dispatch (billing cannot start)",
                _tbl(["Serial", "Customer", "Dispatched", "Status"], [(r["serial_no"], r["customer"], r["dispatch_date"], r["commissioning_status"]) for r in unc])))
    body = "".join("<section><h2>%s</h2>%s</section>" % (H.escape(t), h) for t, h in sec)
    doc = ("<!doctype html><meta charset='utf-8'><title>After-sales report %s</title><style>"
           "body{font:14px system-ui,sans-serif;max-width:1000px;margin:24px auto;color:#1f2933;padding:0 16px}"
           "h1{margin-bottom:0}h2{border-bottom:2px solid #1d4ed8;padding-bottom:4px;margin-top:32px;color:#1d4ed8}h3{margin:16px 0 6px}"
           "table{border-collapse:collapse;width:100%%;margin:6px 0}th,td{border:1px solid #d5dbe3;padding:5px 8px;text-align:left;font-size:13px}"
           "th{background:#eef2f7}.kpis{display:flex;gap:12px;flex-wrap:wrap}.k{border:1px solid #d5dbe3;border-radius:8px;padding:10px 16px}"
           ".k b{display:block;font-size:22px}.k span{color:#52606d;font-size:12px}.muted{color:#7b8794}section{break-inside:avoid-page}"
           "</style><h1>After-sales monthly report - %s</h1><p class='muted'>Generated %s</p>%s") % (period, period, now(), body)
    return doc


def generate(c, period, trigger="manual"):
    os.makedirs(REPORT_DIR, exist_ok=True)
    logic.ensure_period(c, period)
    a, b = period_bounds(period)
    files = []
    name = "aftersales_%s.html" % period
    with open(os.path.join(REPORT_DIR, name), "w", encoding="utf-8") as f:
        f.write(build(c, period))
    files.append(name)
    name = "complaints_%s.csv" % period
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ticket", "serial", "customer", "severity", "category", "status", "engineer", "created", "resolved", "failed_part", "failed_part_lot", "repeat"])
    for r in rows(c, "SELECT k.ticket_no, u.serial_no, cu.name cust, k.severity, k.category, k.status, e.name eng, k.created_at, k.resolved_at, pt.name fp, "
                     "k.failed_part_lot, k.is_repeat FROM complaints k JOIN units u ON u.id=k.unit_id LEFT JOIN customers cu ON cu.id=k.customer_id "
                     "LEFT JOIN users e ON e.id=k.engineer_id LEFT JOIN parts pt ON pt.id=k.failed_part_id WHERE k.created_at BETWEEN ? AND ? ORDER BY k.created_at",
                  (a, b + " 23:59:59")):
        w.writerow([csv_safe(v) for v in r.values()])
    with open(os.path.join(REPORT_DIR, name), "w", encoding="utf-8") as f:
        f.write(buf.getvalue())
    files.append(name)
    name = "reconciliation_%s.csv" % period
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["location", "part_no", "part", "system", "store_count", "ground_count", "status"])
    for m in logic.recon_matrix(c, period):
        w.writerow([csv_safe(v) for v in (m["location"], m["part_no"], m["part"], m["system"], m["store"], m["ground"], m["status"])])
    with open(os.path.join(REPORT_DIR, name), "w", encoding="utf-8") as f:
        f.write(buf.getvalue())
    files.append(name)
    c.execute("INSERT INTO reports(period,kind,files,generated_at,trigger) VALUES(?,?,?,?,?) ON CONFLICT(period,kind) DO UPDATE SET "
              "files=excluded.files, generated_at=excluded.generated_at, trigger=excluded.trigger", (period, "monthly", json.dumps(files), now(), trigger))
    return files


def run_monthly_if_due(c):
    """Idempotent. On/after the 1st, make sure last month's report exists and the new month's recon period is open."""
    cur = period_of()
    prev = prev_period(cur)
    logic.ensure_period(c, cur)
    made = None
    if not one(c, "SELECT 1 x FROM reports WHERE period=? AND kind='monthly'", (prev,)):
        has_data = one(c, "SELECT 1 x FROM complaints LIMIT 1") or one(c, "SELECT 1 x FROM units LIMIT 1")
        if has_data:
            made = generate(c, prev, "scheduled" if dt.date.today().day == 1 else "catch-up")
    c.commit()
    return made
