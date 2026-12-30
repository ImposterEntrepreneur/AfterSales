# After-Sales Control

Zero-dependency web app (Python 3.9+ standard library + SQLite + plain JavaScript).

    python3 app.py seed     # one-time demo data
    python3 app.py          # http://127.0.0.1:8000

Demo logins, password `demo1234`: admin, manager, csr, store, billing, ravi / imran / deepa / karan (engineers).

## What is in it
- **Complaints**: logged against a serial number; severity-based SLA; repeat-breakdown flag; assignment; engineer check-in (with optional GPS); hold for parts.
- **Regenerative client code**: when the engineer marks work complete, a 6-digit code goes to the client's phone on file. The complaint can only become *Resolved* by entering that code. Codes are stored hashed, expire in 48 h, lock after 5 wrong tries, and can be regenerated (old code dies, 30 s cooldown). Engineers cannot see the code or redirect it.
- **Engineers**: live status, current job, check-in/out log with location, SLA %, first-time-fix %, van stock.
- **Inventory**: central store + one van per engineer, full movement ledger. A job's spare need is checked against the engineer's van, then reserved at the store, else flagged SHORT (shown on the dashboard; clears when stock is received).
- **Master data sheet**: one row per serial (PO, lot, invoice, dispatch, commissioning, warranty, contract, monthly bill, PM dates, breakdown counts, spares cost, billing status...). Complaints, spares, billing, PO renewals and commissioning all write to each unit's movement log. CSV import/export.
- **Billing**: monthly bills per unit validated against PO validity, renewal status, remaining PO value and commissioning; blocked ones show the reason.
- **Dashboard**: major/critical breakdowns, repeat units, lot-wise repeated part failures and production-lot clusters, PO expiry/renewal, shortages, engineers.
- **Spare reconciliation**: store and engineers count independently and blind; manager sees system vs store vs ground, resolves variances (ledger adjusted with a mandatory reason) and closes the month.
- **Monthly report**: built automatically on the 1st (HTML + CSV) by a scheduler thread that also catches up after downtime. Cron alternative: `5 0 1 * * cd /path/to/aftersales && python3 app.py report`.

## Before real use
- Set `AS_DEMO=0` so codes are masked in the Client Messages page, and connect an SMS gateway in `db.notify()`.
- Change all demo passwords (`python3 app.py passwd <user> <newpassword>` or the Users page). Run behind HTTPS if exposed beyond localhost (`AS_HOST`, `AS_PORT`).
- Data lives in `data/` (SQLite file, reports, secret.key): back it up.
