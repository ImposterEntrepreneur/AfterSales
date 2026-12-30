"""Database layer: connection, schema, shared helpers."""
import os
import sqlite3
import datetime as dt
import hashlib
import hmac
import secrets

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("AS_DATA", os.path.join(BASE, "data"))
REPORT_DIR = os.path.join(DATA, "reports")
os.makedirs(REPORT_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA, "aftersales.db")

# DEMO_MODE: the "SMS" outbox shows the verification code so the flow can be tried
# without an SMS gateway. Set AS_DEMO=0 in production (codes are then masked in the
# outbox and only handed to the gateway hook in notify()).
DEMO_MODE = os.environ.get("AS_DEMO", "1") == "1"
CODE_TTL_HOURS = 48
CODE_MAX_ATTEMPTS = 5
CODE_REGEN_COOLDOWN_SEC = 30

ROLES = ("admin", "manager", "csr", "engineer", "store", "billing")
SEVERITIES = ("Minor", "Major", "Critical")


class ApiError(Exception):
    def __init__(self, msg, status=400):
        super().__init__(msg)
        self.msg = msg
        self.status = status


def now():
    return dt.datetime.now().replace(microsecond=0).isoformat(sep=" ")


def today():
    return dt.date.today().isoformat()


def add_days(d, n):
    return (dt.date.fromisoformat(d) + dt.timedelta(days=n)).isoformat()


def add_months(d, n):
    d = dt.date.fromisoformat(d)
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    import calendar
    day = min(d.day, calendar.monthrange(y, m)[1])
    return dt.date(y, m, day).isoformat()


def period_of(d=None):
    return (d or today())[:7]


def prev_period(p):
    y, m = int(p[:4]), int(p[5:7])
    m -= 1
    if m == 0:
        y, m = y - 1, 12
    return "%04d-%02d" % (y, m)


def period_bounds(p):
    import calendar
    y, m = int(p[:4]), int(p[5:7])
    return "%s-01" % p, "%s-%02d" % (p, calendar.monthrange(y, m)[1])


def secret():
    p = os.path.join(DATA, "secret.key")
    if not os.path.exists(p):
        fd = os.open(p, os.O_WRONLY | os.O_CREAT, 0o600)
        os.write(fd, secrets.token_hex(32).encode())
        os.close(fd)
    with open(p, "rb") as f:
        return f.read().strip()


def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 150000).hex()
    return "%s$%s" % (salt, h)


def check_pw(pw, stored):
    try:
        salt, h = stored.split("$")
    except ValueError:
        return False
    return hmac.compare_digest(hash_pw(pw, salt).split("$")[1], h)


def conn():
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    c.execute("PRAGMA journal_mode=WAL")
    return c


def rows(c, sql, args=()):
    return [dict(r) for r in c.execute(sql, args)]


def one(c, sql, args=()):
    r = c.execute(sql, args).fetchone()
    return dict(r) if r else None


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  role TEXT NOT NULL, pw_hash TEXT NOT NULL, phone TEXT, email TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS engineers(
  user_id INTEGER PRIMARY KEY REFERENCES users(id), region TEXT, skills TEXT,
  status TEXT DEFAULT 'Available', last_lat REAL, last_lng REAL, last_seen TEXT,
  current_complaint_id INTEGER);
CREATE TABLE IF NOT EXISTS customers(
  id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, contact_person TEXT, phone TEXT,
  email TEXT, address TEXT, city TEXT, region TEXT);
CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY, model TEXT UNIQUE NOT NULL, name TEXT, category TEXT,
  warranty_months INTEGER DEFAULT 12, pm_interval_days INTEGER DEFAULT 90);
CREATE TABLE IF NOT EXISTS purchase_orders(
  id INTEGER PRIMARY KEY, po_number TEXT UNIQUE NOT NULL, customer_id INTEGER REFERENCES customers(id),
  po_date TEXT, start_date TEXT NOT NULL, end_date TEXT NOT NULL, po_value REAL DEFAULT 0,
  service_type TEXT DEFAULT 'AMC', billing_cycle TEXT DEFAULT 'Monthly',
  payment_terms_days INTEGER DEFAULT 30, renewal_status TEXT DEFAULT 'Active', renewal_notes TEXT,
  renewed_to_po_id INTEGER);
CREATE TABLE IF NOT EXISTS units(
  id INTEGER PRIMARY KEY, serial_no TEXT UNIQUE NOT NULL, product_id INTEGER REFERENCES products(id),
  lot_no TEXT, mfg_date TEXT, customer_id INTEGER REFERENCES customers(id),
  po_id INTEGER REFERENCES purchase_orders(id), site_name TEXT, site_city TEXT, region TEXT,
  invoice_no TEXT, dispatch_date TEXT, install_date TEXT,
  commissioning_status TEXT DEFAULT 'Pending', commissioned_date TEXT, commissioned_by INTEGER,
  warranty_start TEXT, warranty_end TEXT, service_type TEXT DEFAULT 'Warranty',
  monthly_bill_amount REAL DEFAULT 0, criticality TEXT DEFAULT 'Medium', sla_hours INTEGER DEFAULT 48,
  last_pm_date TEXT, next_pm_due TEXT, status TEXT DEFAULT 'Active', remarks TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS parts(
  id INTEGER PRIMARY KEY, part_no TEXT UNIQUE NOT NULL, name TEXT NOT NULL, uom TEXT DEFAULT 'Nos',
  unit_cost REAL DEFAULT 0, reorder_level INTEGER DEFAULT 0, lead_time_days INTEGER DEFAULT 7,
  critical INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS product_parts(
  product_id INTEGER REFERENCES products(id), part_id INTEGER REFERENCES parts(id),
  PRIMARY KEY(product_id, part_id));
CREATE TABLE IF NOT EXISTS locations(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, type TEXT NOT NULL, engineer_id INTEGER);
CREATE TABLE IF NOT EXISTS stock(
  part_id INTEGER, location_id INTEGER, qty INTEGER DEFAULT 0, PRIMARY KEY(part_id, location_id));
CREATE TABLE IF NOT EXISTS stock_moves(
  id INTEGER PRIMARY KEY, ts TEXT, part_id INTEGER, from_loc INTEGER, to_loc INTEGER, qty INTEGER,
  move_type TEXT, complaint_id INTEGER, lot_no TEXT, ref TEXT, user_id INTEGER);
CREATE TABLE IF NOT EXISTS complaints(
  id INTEGER PRIMARY KEY, ticket_no TEXT UNIQUE, unit_id INTEGER NOT NULL REFERENCES units(id),
  customer_id INTEGER, reported_by_name TEXT, reported_by_phone TEXT, channel TEXT,
  severity TEXT NOT NULL, category TEXT, description TEXT NOT NULL,
  failed_part_id INTEGER, failed_part_lot TEXT, status TEXT NOT NULL DEFAULT 'Open',
  engineer_id INTEGER, assigned_at TEXT, started_at TEXT, completed_at TEXT, resolved_at TEXT,
  resolution_notes TEXT, root_cause TEXT, hold_count INTEGER DEFAULT 0, reopen_count INTEGER DEFAULT 0,
  created_by INTEGER, created_at TEXT, sla_due TEXT, is_repeat INTEGER DEFAULT 0, warranty_claim INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS complaint_codes(
  id INTEGER PRIMARY KEY, complaint_id INTEGER NOT NULL, code_hash TEXT NOT NULL, salt TEXT NOT NULL,
  created_at TEXT, expires_at TEXT, attempts INTEGER DEFAULT 0, status TEXT DEFAULT 'Active',
  generated_by INTEGER, sent_to TEXT);
CREATE TABLE IF NOT EXISTS complaint_parts(
  id INTEGER PRIMARY KEY, complaint_id INTEGER NOT NULL, part_id INTEGER NOT NULL,
  qty_required INTEGER NOT NULL, qty_van INTEGER DEFAULT 0, qty_store INTEGER DEFAULT 0,
  qty_issued INTEGER DEFAULT 0, qty_consumed INTEGER DEFAULT 0, status TEXT DEFAULT 'Requested',
  requested_by INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS unit_events(
  id INTEGER PRIMARY KEY, unit_id INTEGER, complaint_id INTEGER, ts TEXT, type TEXT, summary TEXT, user_id INTEGER);
CREATE INDEX IF NOT EXISTS ix_ev_unit ON unit_events(unit_id, ts);
CREATE TABLE IF NOT EXISTS engineer_activity(
  id INTEGER PRIMARY KEY, engineer_id INTEGER, complaint_id INTEGER, ts TEXT, event TEXT,
  lat REAL, lng REAL, note TEXT);
CREATE TABLE IF NOT EXISTS bills(
  id INTEGER PRIMARY KEY, unit_id INTEGER, po_id INTEGER, period TEXT, amount REAL,
  status TEXT, block_reason TEXT, invoice_no TEXT, generated_at TEXT, raised_at TEXT, raised_by INTEGER,
  UNIQUE(unit_id, period));
CREATE TABLE IF NOT EXISTS recon_periods(
  period TEXT PRIMARY KEY, status TEXT DEFAULT 'Open', opened_at TEXT, closed_at TEXT, closed_by INTEGER);
CREATE TABLE IF NOT EXISTS recon_entries(
  id INTEGER PRIMARY KEY, period TEXT, side TEXT, location_id INTEGER, part_id INTEGER,
  counted_qty INTEGER, remarks TEXT, user_id INTEGER, updated_at TEXT,
  UNIQUE(period, side, location_id, part_id));
CREATE TABLE IF NOT EXISTS recon_submissions(
  period TEXT, side TEXT, location_id INTEGER, user_id INTEGER, submitted_at TEXT,
  PRIMARY KEY(period, side, location_id));
CREATE TABLE IF NOT EXISTS recon_results(
  id INTEGER PRIMARY KEY, period TEXT, location_id INTEGER, part_id INTEGER, system_qty INTEGER,
  store_qty INTEGER, ground_qty INTEGER, status TEXT, accepted_qty INTEGER, note TEXT,
  resolved_by INTEGER, resolved_at TEXT, UNIQUE(period, location_id, part_id));
CREATE TABLE IF NOT EXISTS reports(
  id INTEGER PRIMARY KEY, period TEXT, kind TEXT, files TEXT, generated_at TEXT, trigger TEXT, UNIQUE(period, kind));
CREATE TABLE IF NOT EXISTS outbox(
  id INTEGER PRIMARY KEY, ts TEXT, channel TEXT, recipient TEXT, message TEXT, complaint_id INTEGER);
CREATE INDEX IF NOT EXISTS ix_cmp_unit ON complaints(unit_id, created_at);
CREATE INDEX IF NOT EXISTS ix_cmp_status ON complaints(status);
"""


def init_db():
    c = conn()
    c.executescript(SCHEMA)
    c.commit()
    c.close()


# ---------- shared domain helpers ----------

def unit_event(c, unit_id, typ, summary, user_id=None, complaint_id=None):
    c.execute("INSERT INTO unit_events(unit_id,complaint_id,ts,type,summary,user_id) VALUES(?,?,?,?,?,?)",
              (unit_id, complaint_id, now(), typ, summary, user_id))


def notify(c, recipient, message, complaint_id=None, channel="SMS", sensitive=None):
    """Queue a client message. `sensitive` (e.g. a verification code) is masked in the outbox
    unless DEMO_MODE. Plug a real SMS/email gateway in here."""
    shown = message
    if sensitive and not DEMO_MODE:
        shown = message.replace(sensitive, "******")
    c.execute("INSERT INTO outbox(ts,channel,recipient,message,complaint_id) VALUES(?,?,?,?,?)",
              (now(), channel, recipient or "(no number on file)", shown, complaint_id))


def qty_at(c, part_id, loc_id):
    r = c.execute("SELECT qty FROM stock WHERE part_id=? AND location_id=?", (part_id, loc_id)).fetchone()
    return r[0] if r else 0


def move(c, part_id, from_loc, to_loc, qty, mtype, user_id=None, complaint_id=None, lot_no=None, ref=None):
    qty = int(qty)
    if qty <= 0:
        raise ApiError("Quantity must be positive")
    if from_loc is not None:
        have = qty_at(c, part_id, from_loc)
        if have < qty:
            raise ApiError("Insufficient stock (have %d, need %d)" % (have, qty))
        c.execute("UPDATE stock SET qty=qty-? WHERE part_id=? AND location_id=?", (qty, part_id, from_loc))
    if to_loc is not None:
        c.execute("INSERT INTO stock(part_id,location_id,qty) VALUES(?,?,?) "
                  "ON CONFLICT(part_id,location_id) DO UPDATE SET qty=qty+excluded.qty", (part_id, to_loc, qty))
    c.execute("INSERT INTO stock_moves(ts,part_id,from_loc,to_loc,qty,move_type,complaint_id,lot_no,ref,user_id) "
              "VALUES(?,?,?,?,?,?,?,?,?,?)", (now(), part_id, from_loc, to_loc, qty, mtype, complaint_id, lot_no, ref, user_id))


def central_loc(c):
    return one(c, "SELECT id FROM locations WHERE type='STORE' ORDER BY id LIMIT 1")["id"]


def van_loc(c, eng_id):
    r = one(c, "SELECT id FROM locations WHERE type='VAN' AND engineer_id=?", (eng_id,))
    return r["id"] if r else None


def csv_safe(v):
    """Neutralise spreadsheet formula injection in exported CSV cells."""
    if v is None:
        return ""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return v
