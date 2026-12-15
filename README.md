# Youth League Kondotty Constituency  – Operational Fund Management System

A Django web application that manages the distribution of **30,000 pre-printed tickets (00001–30000)** through a
four-level hierarchy – **Super Admin → Admin → Area Coordinator → Unit Coordinator** – with immediate
full-payment collection, WhatsApp receipt sharing, role-based dashboards, search, notifications, Excel/PDF reports
and English / Malayalam support.

* Backend: Python, Django 5.2 · Frontend: Django templates, Bootstrap 5 (bundled locally), vanilla JS
* Development DB: **SQLite** (zero setup) · Production DB: **PostgreSQL** (environment variables)
* Architecture, data model and the decisions taken on ambiguous requirements: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)

---

## 1. Quick start (development, SQLite)

```powershell
# Windows PowerShell (use `python3` / `source .venv/bin/activate` on Linux/macOS)
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

copy .env.example .env                    # optional (default PRODUCTION=false = SQLite)
python manage.py migrate                   # creates db.sqlite3
python manage.py init_tickets              # creates ticket rows 00001..30000 (idempotent)
python manage.py createsuperuser           # creates the initial Super Admin (see §2)
python manage.py runserver
```

Open <http://127.0.0.1:8000/> and log in. Everything runs without PostgreSQL.

### First-run checklist (as Super Admin)
1. **Ticket price** → menu *Ticket price*. Collection entries are blocked until a price is set.
2. **Admins** → *Admins → Create Admin* (you choose username + initial password).
3. **Allocation** → give every Admin one continuous range (e.g. `00001–10000`).
4. Admins create panchayats / Area Coordinators and allocate ranges; Area Coordinators create Unit
   Coordinators and allocate ranges; Unit Coordinators start recording collections.

## 2. Creating the initial Super Admin

```powershell
python manage.py createsuperuser
```
You are prompted for *Username*, *Full name* and *Password*. For non-interactive setups:

```powershell
$env:DJANGO_SUPERUSER_PASSWORD = "choose-a-strong-password"
python manage.py createsuperuser --noinput --username owner --full_name "Super Owner"
```
The created account has the `super_admin` role. There is intentionally **no Django admin site** (so no back door around
the hierarchy rules), no self-service password change/reset and no activation/deactivation of accounts.

## 3. Roles at a glance

| Role | Creates | Allocates tickets to | Sees | Reports |
|---|---|---|---|---|
| Super Admin | Admins | Admins | everything | yes |
| Admin | Panchayats, Area Coordinators | Area Coordinators | own branch only | yes (branch) |
| Area Coordinator | Unit Coordinators | Unit Coordinators | whole panchayat – **including other coordinators of the same panchayat**, with full recipient/collection detail | yes (panchayat) |
| Unit Coordinator | – | – | own records only | **no** |

Every view is guarded by a backend role check **and** queries through scope helpers in
[`core/scope.py`](core/scope.py); lookups by id use scoped querysets, so foreign ids return 404 (no IDOR).

## 4. How tickets work

* `Ticket` has one row per printed ticket (primary key = ticket number); numbers are displayed zero-padded (`00125`).
* Allocation is range-based (start / end picker with live total). One continuous range per user, non-overlapping,
  within the allocator's own range, fixed once set. Recipients get an in-app notification with the range.
* Unit Coordinators never type ticket numbers: saving a valid entry assigns the **next available ticket in their
  range atomically**. A failed entry consumes no ticket. "Number of tickets" lets one recipient receive several tickets.
* The amount is always the configured fixed ticket price (full payment, no partials/instalments). Cash needs no
  reference; UPI requires a transaction ID/reference.
* After saving, **Share Receipt on WhatsApp** opens `https://wa.me/<whatsapp-number>?text=…` with the receipt prefilled
  (English or Malayalam). Nothing is sent automatically; no WhatsApp Business API, no PDF receipt.

## 5. Language support (English / Malayalam)

The EN / മല switch is in the top bar (also on the login page). Strings use Django i18n; Malayalam is stored in
`locale/ml/LC_MESSAGES/django.po` (+ compiled `.mo`). Form input survives a language switch: the form data is kept in
`sessionStorage` before the switch request and restored afterwards (passwords are never stored).

GNU gettext is **not** required. To change or add translations:

```powershell
python scripts/makemessages.py ml          # extract new strings into django.po
# edit scripts/ml_translations.py (msgid -> Malayalam)   or edit the .po directly
python scripts/apply_translations.py       # fills the .po and compiles django.mo
```
(With gettext installed, `django-admin makemessages -l ml` / `compilemessages` work as usual.)

## 6. Running the tests (SQLite)

```powershell
python manage.py test tests            # 122 tests, ~2 min
python manage.py test tests.test_concurrency   # threaded concurrency tests only
```
Coverage: authentication, role permissions, Admin branch isolation, same-panchayat mutual visibility, Unit Coordinator
isolation, range allocation, overlap prevention, automatic ticket assignment, concurrent assignment, duplicate
prevention, full-payment and UPI validation, collection-edit permissions, WhatsApp receipt generation, report access
restrictions and Excel/PDF exports, dashboards (numbers come from the DB) and DB constraints.

> SQLite is used for development tests only. Its locking is **not** a guarantee for production; safety comes from
> transactions, row locks and conditional updates (see `docs/ARCHITECTURE.md`). Always run the PostgreSQL procedure
> below before go-live.

## 7. PostgreSQL

### 7.1 Install and create the database
```bash
# Debian/Ubuntu example
sudo apt install postgresql
sudo -u postgres psql <<'SQL'
CREATE USER pravarthana WITH PASSWORD 'choose-a-strong-password';
CREATE DATABASE pravarthana OWNER pravarthana ENCODING 'UTF8';
SQL
```
(Windows: install PostgreSQL from postgresql.org, then run the same SQL in *SQL Shell (psql)*.)
The driver (`psycopg` 3) is already in `requirements.txt`.

### 7.2 PostgreSQL concurrency & production-behaviour test procedure

The concurrency tests in `tests/test_concurrency.py` use real threads and real commits; run the **whole** suite
against PostgreSQL with the development settings switched to the PostgreSQL engine:

```powershell
# the DB user needs CREATEDB so Django can create/destroy "test_pravarthana"
#   ALTER USER pravarthana CREATEDB;
$env:PRODUCTION  = "true"
$env:DJANGO_SECRET_KEY = "any-long-text"
$env:DB_NAME     = "pravarthana"
$env:DB_USER     = "pravarthana"
$env:DB_PASSWORD = "choose-a-strong-password"
$env:DB_HOST     = "localhost"
python manage.py migrate --check          # connectivity + migrations applicable
python manage.py test tests --parallel 1  # full suite on PostgreSQL
python manage.py test tests.test_concurrency -v 2
```
Expected: all tests pass. The concurrency tests assert that with 12 simultaneous requests
* every Unit Coordinator entry gets a distinct, gap-free ticket and there are no duplicates;
* when 5 tickets remain exactly 5 of 12 simultaneous entries succeed, the rest are refused;
* a double-submitted form (same submission key) creates one record;
* simultaneous overlapping allocation requests: exactly one wins; ranges never overlap; the same user is allocated once.

Additional manual production checks on PostgreSQL:
1. `python manage.py migrate` on an empty database, then `python manage.py init_tickets` → `SELECT count(*) FROM tickets_ticket;` = 30000.
2. Constraint check (should fail): `UPDATE tickets_ticket SET status='distributed' WHERE number=1;` (distributed without a unit).
3. Open two browser sessions as the same Unit Coordinator and press *Save* at the same time – tickets must be consecutive.
4. `python manage.py check --deploy` with the production environment variables set.

> The development machine used to build this project had no PostgreSQL server installed, so the PostgreSQL run
> above was **not executed there**. Run it once on your PostgreSQL instance before go-live. The code deliberately does
> not depend on SQLite behaviour (row-count verified conditional `UPDATE`s, `SELECT … FOR UPDATE`, unique/CHECK constraints).

## 8. Production deployment

1. Provision PostgreSQL (§7.1) and a Linux host with Python 3.11+ (Django 5.2 supports 3.10–3.13).
2. Create `.env` on the server with `PRODUCTION=true`, `DJANGO_SECRET_KEY` and `DB_PASSWORD` (see [`.env.example`](.env.example)); the domain and database name are in `config/settings.py`. **Required:** `DJANGO_SECRET_KEY`,
   `DJANGO_ALLOWED_HOSTS`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, `DB_HOST` – the app refuses to start without them.
   Do not commit real values.
3. Install and prepare:
   ```bash
   python -m venv .venv && . .venv/bin/activate
   pip install -r requirements.txt
   python manage.py migrate
   python manage.py init_tickets
   python manage.py createsuperuser
   python manage.py collectstatic --noinput
   ```
4. Run with gunicorn behind nginx (TLS terminated by nginx, which must send `X-Forwarded-Proto`):
   ```bash
   gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 3 --timeout 60
   ```
   Static files are served by WhiteNoise (`collectstatic`), so nginx only needs to proxy to gunicorn.
   Example systemd unit: `ExecStart=/srv/pravarthana/.venv/bin/gunicorn config.wsgi:application --bind 127.0.0.1:8000 --workers 3`
   with `EnvironmentFile=/etc/pravarthana.env`.
5. `python manage.py check --deploy` should report no errors (HSTS preload is the only optional warning).
6. Back up PostgreSQL regularly with `pg_dump` (the application has no backup module by design).

Production settings enable secure/HttpOnly cookies, HTTPS redirect, HSTS, `X-Frame-Options: DENY`, and a one-year
refreshed session cookie (users stay logged in on several devices and log out manually).

## 9. Project layout

```
config/            settings.py (one file; PRODUCTION flag in .env), urls, wsgi/asgi
core/              SiteSettings (ticket price), scope helpers, role decorator, template tags, utils
accounts/          User (role + parent + panchayat), Panchayat, login, account creation, password reset
tickets/           Ticket, TicketAllocation, allocation service + range picker, init_tickets command
collection/        Recipient, Collection, atomic auto-assignment, editing, WhatsApp receipt
notifications/     in-app allocation notifications
dashboard/         role dashboards (all numbers from DB aggregates)
search/            scoped search (ticket / name / phone / WhatsApp / house no.)
reports/           Excel (openpyxl) + PDF (reportlab) exports
templates/ static/ locale/ scripts/ tests/ docs/
```

## 10. Notes and known limitations

* **PDF & Malayalam:** ReportLab cannot do complex-script shaping, so Malayalam conjuncts in PDF reports may render
  imperfectly (the bundled Noto Sans Malayalam font avoids missing glyphs). Excel exports are exact; PDF headings are English.
* Business-rule defaults chosen where the requirements were ambiguous are listed in `docs/ARCHITECTURE.md` §4
  (e.g. one panchayat belongs to one Admin; peers can *view* each other's data but only manage their own Unit
  Coordinators; amount is always the configured price, snapshotted per collection; unit name is mandatory for receipts).
  Please review them.
* Phone numbers: 10-digit Indian mobiles or `+<country code>…` for other countries; stored normalised (`+91…`).
