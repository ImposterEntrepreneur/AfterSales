# After-Sales Control: handoff notes

Summary of the conversation and the current state of the project, for the developer taking it over.

## Original request
A web app for the after-sales department of a manufacturing company:
1. Log customer complaints.
2. Resolve a complaint **only after taking a regenerative (verification) code from the client**.
3. Track field engineers.
4. Make sure the spares engineers need are available to them.
5. A **master data sheet** linked to every movement elsewhere: PO number, serial number, commissioning status, monthly bill to be raised after checking the PO connected to the product, plus best-practice columns.
6. A **dashboard** for major/repeated breakdowns, lot-wise repeated part issues, upcoming PO expiry and renewal dates, etc.
7. A **spare reconciliation** format updated independently by the store and the ground team.
8. A **report generated automatically on the 1st of every month**.

## Decisions made
- **Stack:** Python 3.9+ standard library, SQLite, plain JavaScript front end, no dependencies. Node was not installed on the dev machine, and this needs nothing to install.
- **"Regenerative code"** was interpreted as a client verification code (OTP-style) that can be regenerated. Confirm this with the business.
- **"PO"** was interpreted as the client's service contract (AMC / CMC / Rental) that billing is validated against. Currency is hard-coded to INR.
- **Demo mode (`AS_DEMO=1`, default):** there is no SMS gateway, so client messages, including the verification code, appear on the "Client Messages" page. Engineers cannot open that page.

## Layout
| File | Purpose |
|---|---|
| `app.py` | HTTP server, routes, role checks, CLI (`seed`, `report`, `passwd`), monthly scheduler thread |
| `db.py` | Schema, connection, helpers (`notify()` is the SMS/email hook), config constants |
| `logic.py` | Complaint workflow, code generation/verification, spare planning, billing rules, reconciliation, dashboard queries |
| `master.py` | Master data sheet query, unit detail, commissioning, CSV import/export |
| `reports.py` | Monthly report (HTML + CSVs) and the "run if due" logic |
| `seed.py` | Demo data |
| `static/` | Front end: `core.js` (helpers, router, dashboard), `pages_ops.js` (complaints, engineers), `pages_data.js` (master, units, POs, billing), `pages_stock.js` (inventory, reconciliation, reports, users) |

## Key business rules (all enforced server-side, in `logic.py`)
- Complaint flow: Open -> Assigned -> In Progress (-> Awaiting Parts) -> Pending Verification -> Resolved.
- **Resolved is reachable only through `resolve()` with a valid code.** There is no override endpoint.
- Code: 6 digits, stored as a keyed HMAC (never in plaintext), 48 h expiry, locked after 5 wrong attempts, regeneration supersedes older codes (30 s cooldown), always sent to the phone on the complaint (engineers cannot change it).
- Spares: `plan_row()` checks the engineer's van first, then reserves at the central store, else marks the line `Short`. `retry_short()` re-plans when stock arrives.
- Billing (`generate_bills`): a bill is Ready only if the unit has a PO, the PO is not Lapsed/Closed, the period falls within the PO dates, the unit is commissioned, a monthly rate is set, and the PO value is not exhausted. Otherwise it is Blocked with a reason.
- Reconciliation: store and ground counts are blind (system quantity and the other side are hidden from them). The manager resolves variances, which posts a ledger `ADJUST` with a mandatory reason. Closing the period carries unresolved lines forward.
- Monthly report: the scheduler thread checks every minute and, on or after the 1st, builds last month's report once (it also catches up after downtime). `python3 app.py report` does the same and is cron-friendly.

## Running it
```bash
python3 app.py seed     # one time, demo data
python3 app.py          # http://127.0.0.1:8000
```
Demo logins (password `demo1234`): admin, manager, csr, store, billing, ravi, imran, deepa, karan (engineers).
Env vars: `AS_HOST`, `AS_PORT`, `AS_DEMO`, `AS_DATA` (data directory).

## What was tested
- API smoke test: full complaint flow with wrong/right codes and attempt counting, role blocking, reconciliation scope, billing, report generation.
- Every page loaded as each role in a browser with no render errors.
- Visually checked: dashboard and one complaint page only. Forms and modals have not been exercised by hand, and there are no automated tests.

## Known gaps and next steps
- **Hosting:** not deployed. Render's free tier has an ephemeral disk, so SQLite data would be lost on restart; use a paid persistent disk or move to Postgres (the data layer is raw SQL on sqlite3).
- Before any public deployment: set `AS_DEMO=0`, change all passwords, connect an SMS gateway in `db.notify()`, add the `Secure` flag to the session cookie, serve over HTTPS, and read `PORT` (the app currently reads `AS_PORT` and binds 127.0.0.1 by default).
- Billing has no pro-rating for part months.
- No automated test suite, no password-reset flow, no email delivery of the monthly report.
- The server is single-process; the scheduler is an in-process thread.

## Repository status
Local git repo on `main` with one commit. Remote set to `https://github.com/ImposterEntrepreneur/AfterSales.git`. At the time of writing the push had **not completed** (no GitHub credentials on the dev machine; the owner was pushing manually).
