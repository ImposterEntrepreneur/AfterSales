"""Demo data. Run once on an empty database: python3 app.py seed"""
import os
import random
import datetime as dt
from db import (conn, init_db, rows, one, hash_pw, now, today, add_days, add_months, period_of, prev_period,
                move, central_loc, van_loc, unit_event)
import logic

PW = os.environ.get("AS_DEMO_PASSWORD", "demo1234")


def seed():
    init_db()
    c = conn()
    if one(c, "SELECT 1 x FROM users"):
        print("Database already has data - not seeding.")
        return
    R = random.Random(7)
    T = dt.date.today()

    def D(n):
        return (T + dt.timedelta(days=n)).isoformat()

    def user(un, name, role, phone):
        return c.execute("INSERT INTO users(username,name,role,pw_hash,phone,email) VALUES(?,?,?,?,?,?)",
                         (un, name, role, hash_pw(PW), phone, un + "@example.com")).lastrowid
    admin = user("admin", "Anita Admin", "admin", "9800000001")
    mgr = user("manager", "Manoj Menon (Service Manager)", "manager", "9800000002")
    csr = user("csr", "Chitra Rao (Helpdesk)", "csr", "9800000003")
    store = user("store", "Sunil Kumar (Storekeeper)", "store", "9800000004")
    user("billing", "Bhavna Shah (Billing)", "billing", "9800000005")
    engs = []
    for un, name, reg, sk in (("ravi", "Ravi Patel", "West", "Hydraulics, Press"), ("imran", "Imran Sheikh", "West", "CNC, Electrical"),
                              ("deepa", "Deepa Nair", "South", "Compressors, Chillers"), ("karan", "Karan Verma", "North", "Hydraulics, CNC")):
        uid = user(un, name, "engineer", "98100000%02d" % len(engs))
        c.execute("INSERT INTO engineers(user_id,region,skills) VALUES(?,?,?)", (uid, reg, sk))
        c.execute("INSERT INTO locations(name,type,engineer_id) VALUES(?,?,?)", ("Van - " + name, "VAN", uid))
        engs.append(uid)
    c.execute("INSERT INTO locations(name,type) VALUES('Main Store','STORE')")

    prods = {}
    for model, name, cat, wm, pm in (("HP-200", "Hydraulic Press 200T", "Press", 12, 90), ("CC-50", "CNC Controller 50", "Controls", 18, 180),
                                     ("AC-75", "Screw Compressor 75kW", "Compressor", 12, 90), ("CH-10", "Process Chiller 10TR", "Chiller", 24, 120)):
        prods[model] = c.execute("INSERT INTO products(model,name,category,warranty_months,pm_interval_days) VALUES(?,?,?,?,?)",
                                 (model, name, cat, wm, pm)).lastrowid
    P = {}
    for no, name, cost, ro, lt, crit, ms in (
            ("SP-1001", "Hydraulic Seal Kit", 1800, 6, 10, 1, ["HP-200"]), ("SP-1002", "Pressure Sensor", 3200, 4, 14, 1, ["HP-200", "AC-75"]),
            ("SP-1003", "Hydraulic Pump", 42000, 2, 21, 1, ["HP-200"]), ("SP-2001", "Servo Drive Module", 28000, 2, 30, 1, ["CC-50"]),
            ("SP-2002", "Display Panel", 9500, 2, 20, 0, ["CC-50"]), ("SP-2003", "Control PCB", 15500, 3, 25, 1, ["CC-50", "CH-10"]),
            ("SP-3001", "Air Filter Element", 650, 10, 5, 0, ["AC-75"]), ("SP-3002", "Oil Separator", 2400, 5, 10, 0, ["AC-75"]),
            ("SP-3003", "Inlet Valve Assembly", 7600, 3, 15, 1, ["AC-75"]), ("SP-4001", "Compressor (Scroll)", 58000, 1, 35, 1, ["CH-10"]),
            ("SP-4002", "Refrigerant R410A (kg)", 900, 20, 4, 0, ["CH-10"]), ("SP-4003", "Fan Motor", 6200, 3, 12, 0, ["CH-10"]),
            ("SP-5001", "Contactor 40A", 750, 8, 6, 0, ["HP-200", "AC-75", "CH-10"]), ("SP-5002", "Temperature Probe", 480, 8, 6, 0, ["AC-75", "CH-10"])):
        P[no] = c.execute("INSERT INTO parts(part_no,name,unit_cost,reorder_level,lead_time_days,critical) VALUES(?,?,?,?,?,?)",
                          (no, name, cost, ro, lt, crit)).lastrowid
        for m in ms:
            c.execute("INSERT INTO product_parts VALUES(?,?)", (prods[m], P[no]))
    cen = central_loc(c)
    low = {"SP-2001": 1, "SP-4001": 1, "SP-3003": 2, "SP-1003": 0}
    for no, pid in P.items():
        q = low.get(no, R.randint(5, 30))
        if q:
            move(c, pid, None, cen, q, "RECEIPT", store, lot_no="OPENING", ref="Opening stock")
        for e in engs:
            if R.random() < 0.55:
                move(c, pid, None, van_loc(c, e), R.randint(1, 3), "RECEIPT", store, ref="Opening van stock")

    custs = {}
    for name, cp, city, reg in (("Apex Forgings Pvt Ltd", "S. Iyer", "Pune", "West"), ("Bharat Auto Components", "R. Gupta", "Chennai", "South"),
                                ("Crown Plastics Ltd", "M. Dsouza", "Mumbai", "West"), ("Delta Steelworks", "A. Singh", "Ludhiana", "North"),
                                ("Evergreen Foods", "P. Menon", "Kochi", "South"), ("Fortune Textiles", "K. Mehta", "Surat", "West")):
        custs[name] = c.execute("INSERT INTO customers(name,contact_person,phone,email,city,region) VALUES(?,?,?,?,?,?)",
                                (name, cp, "97%08d" % R.randint(0, 99999999), cp.split()[1].lower() + "@example.com", city, reg)).lastrowid
    cl = list(custs.values())
    pos = []
    for i, (cust, st, en, val, svc, status) in enumerate((
            (0, -300, 65, 900000, "AMC", "Active"), (0, -200, 165, 1200000, "CMC", "Active"), (1, -400, -20, 700000, "AMC", "Active"),
            (1, -100, 265, 1500000, "AMC", "Active"), (2, -330, 35, 800000, "CMC", "Renewal Initiated"), (3, -240, 12, 600000, "AMC", "Active"),
            (4, -150, 215, 40000, "AMC", "Active"), (5, -360, 5, 500000, "Rental", "Active"))):
        pos.append(c.execute("INSERT INTO purchase_orders(po_number,customer_id,po_date,start_date,end_date,po_value,service_type,renewal_status) VALUES(?,?,?,?,?,?,?,?)",
                             ("PO/%d/%04d" % (T.year, 1200 + i * 7), cl[cust], D(st - 5), D(st), D(en), val, svc, status)).lastrowid)
    lots = {"HP-200": ["L2601", "L2603"], "CC-50": ["L2602", "L2604"], "AC-75": ["L2605", "L2606"], "CH-10": ["L2607", "L2608"]}
    units = []
    n = 0
    for i in range(40):
        model = list(prods)[i % 4]
        cidx = R.randrange(6)
        cust_pos = [pos[j] for j in range(len(pos)) if (j in (0, 1) and cidx == 0) or (j in (2, 3) and cidx == 1) or (j == 4 and cidx == 2) or (j == 5 and cidx == 3) or (j == 6 and cidx == 4) or (j == 7 and cidx == 5)]
        disp = R.randint(-420, -20)
        st = "Commissioned" if R.random() < .85 else R.choice(["Pending", "Scheduled", "Failed"])
        cdate = D(disp + R.randint(5, 20)) if st == "Commissioned" else None
        pm = prods[model]
        wm = one(c, "SELECT warranty_months w, pm_interval_days p FROM products WHERE id=?", (pm,))
        svc = R.choice(["Warranty", "AMC", "AMC", "CMC", "Rental"]) if cust_pos else "Warranty"
        if svc != "Warranty" and not cust_pos:
            svc = "Warranty"
        po = R.choice(cust_pos) if svc != "Warranty" and cust_pos else None
        if svc == "Warranty" and cdate and R.random() < .3 and cust_pos:
            po = R.choice(cust_pos); svc = "AMC"
        amt = {"AMC": 9000, "CMC": 14000, "Rental": 20000}.get(svc, 0) * R.choice([1, 1, 1.5, 2]) if po else 0
        if po == pos[6]:
            amt = 12000
        uid = c.execute(
            "INSERT INTO units(serial_no,product_id,lot_no,mfg_date,customer_id,po_id,site_name,site_city,region,invoice_no,dispatch_date,install_date,"
            "commissioning_status,commissioned_date,commissioned_by,warranty_start,warranty_end,service_type,monthly_bill_amount,criticality,sla_hours,"
            "last_pm_date,next_pm_due,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("%s-%05d" % (model[:2], 4100 + i), pm, R.choice(lots[model]), D(disp - 25), cl[cidx], po,
             "Plant %d" % R.randint(1, 3), one(c, "SELECT city FROM customers WHERE id=?", (cl[cidx],))["city"],
             one(c, "SELECT region FROM customers WHERE id=?", (cl[cidx],))["region"], "INV-%05d" % (2100 + i), D(disp), cdate,
             st, cdate, R.choice(engs) if cdate else None, cdate, add_months(cdate, wm["w"]) if cdate else None, svc, amt,
             R.choice(["High", "Medium", "Medium", "Low"]), R.choice([24, 48, 48, 72]), cdate, add_days(cdate, wm["p"] + R.randint(-60, 30)) if cdate else None,
             "Active", now())).lastrowid
        unit_event(c, uid, "Dispatch", "Dispatched against invoice INV-%05d" % (2100 + i))
        if cdate:
            unit_event(c, uid, "Commissioning", "Commissioned")
        units.append(uid)

    # history of resolved complaints
    cats = ["Hydraulic leak", "Electrical fault", "Controller error", "Noise/vibration", "Performance drop", "Component failure"]
    fail_lots = {P["SP-1001"]: "SEAL-7781", P["SP-2003"]: "PCB-B19"}
    commissioned = [u for u in units if one(c, "SELECT 1 x FROM units WHERE id=? AND commissioning_status='Commissioned'", (u,))]
    hot = commissioned[:3]
    for i in range(34):
        u = hot[i % 3] if i < 9 else R.choice(commissioned)
        un = one(c, "SELECT * FROM units WHERE id=?", (u,))
        created = dt.datetime.now() - dt.timedelta(days=R.randint(3, 170), hours=R.randint(0, 20))
        sev = R.choice(["Minor", "Minor", "Major", "Critical"] if i % 5 else ["Major"])
        fp = R.choice([P["SP-1001"], P["SP-2003"], P["SP-3001"], P["SP-4003"], None])
        flot = fail_lots.get(fp) if fp in fail_lots and R.random() < .8 else (("LOT-%d" % R.randint(10, 12)) if fp else None)
        eng = R.choice(engs)
        res = created + dt.timedelta(hours=R.randint(4, 90))
        sla = created + dt.timedelta(hours=un["sla_hours"] * {"Critical": .5, "Major": .75, "Minor": 1}[sev])
        cur = c.execute("INSERT INTO complaints(unit_id,customer_id,reported_by_name,reported_by_phone,channel,severity,category,description,failed_part_id,failed_part_lot,"
                        "status,engineer_id,assigned_at,started_at,completed_at,resolved_at,resolution_notes,hold_count,created_by,created_at,sla_due,is_repeat) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (u, un["customer_id"], "Client contact", "9700000000", "Phone", sev, R.choice(cats), "Reported issue on unit (historic)", fp, flot, "Resolved",
                         eng, created.isoformat(" ", "seconds"), (created + dt.timedelta(hours=3)).isoformat(" ", "seconds"), res.isoformat(" ", "seconds"),
                         res.isoformat(" ", "seconds"), "Fixed on site.", R.choice([0, 0, 0, 1]), csr, created.isoformat(" ", "seconds"),
                         sla.isoformat(" ", "seconds"), 1 if i >= 3 and u in hot else 0))
        c.execute("UPDATE complaints SET ticket_no=? WHERE id=?", ("CMP-%s-%05d" % (created.year, cur.lastrowid), cur.lastrowid))
        unit_event(c, u, "Complaint", "CMP-%05d logged and resolved (historic)" % cur.lastrowid)

    # live complaints through the real workflow
    uc = {"id": csr, "name": "Chitra Rao", "role": "csr"}
    um = {"id": mgr, "name": "Manoj Menon", "role": "manager"}
    live = []
    for j, (sev, cat, desc) in enumerate((("Critical", "Hydraulic leak", "Main cylinder leaking oil, line stopped"), ("Major", "Controller error", "E-47 servo fault, intermittent"),
                                          ("Minor", "Noise/vibration", "Unusual noise from fan"), ("Major", "Component failure", "Inlet valve stuck, pressure low"),
                                          ("Minor", "Performance drop", "Cooling capacity reduced"), ("Critical", "Electrical fault", "Tripping on start-up"))):
        live.append(logic.create_complaint(c, uc, {"unit_id": commissioned[3 + j * 4], "severity": sev, "category": cat, "description": desc}))
    ue = lambda i: {"id": engs[i], "name": "eng", "role": "engineer"}
    logic.assign(c, um, live[0], engs[0]); logic.add_part_need(c, um, live[0], P["SP-1001"], 2); logic.add_part_need(c, um, live[0], P["SP-1003"], 1)
    logic.start(c, ue(0), live[0], 18.52, 73.85)
    logic.assign(c, um, live[1], engs[1]); logic.add_part_need(c, um, live[1], P["SP-2001"], 2)
    logic.assign(c, um, live[2], engs[2]); logic.start(c, ue(2), live[2], 9.93, 76.27)
    logic.assign(c, um, live[3], engs[2]); logic.add_part_need(c, um, live[3], P["SP-3003"], 3)
    logic.assign(c, um, live[4], engs[3]); logic.start(c, ue(3), live[4], 30.9, 75.85)
    logic.complete(c, ue(3), live[4], {"resolution_notes": "Cleaned condenser, topped up refrigerant", "root_cause": "Dirty coil"})

    # billing + reconciliation
    prev = prev_period(period_of())
    logic.generate_bills(c, um, prev)
    for b in rows(c, "SELECT id FROM bills WHERE period=? AND status='Ready' LIMIT 12", (prev,)):
        logic.raise_bill(c, um, b["id"], "TI-%s-%03d" % (prev.replace("-", ""), b["id"]))
    logic.generate_bills(c, um, period_of())
    p = period_of()
    logic.ensure_period(c, p)
    for part in list(P.values())[:6]:
        sysq = one(c, "SELECT qty FROM stock WHERE part_id=? AND location_id=?", (part, cen))
        q = sysq["qty"] if sysq else 0
        c.execute("INSERT INTO recon_entries(period,side,location_id,part_id,counted_qty,user_id,updated_at) VALUES(?,?,?,?,?,?,?)",
                  (p, "STORE", cen, part, q - (1 if part == P["SP-1002"] else 0), store, now()))
    c.commit()
    c.close()
    print("Seeded demo data. Logins (password %s): admin, manager, csr, store, billing, ravi, imran, deepa, karan" % PW)
