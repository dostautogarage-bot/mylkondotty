# Architecture & Implementation Plan

Youth League Kondotty Constituency  – Operational Fund Management System

## 1. Django apps

| App | Responsibility |
|---|---|
| `config` | Project package. `settings.py` - the single settings file; the `PRODUCTION` flag in `.env` switches SQLite (laptop) / PostgreSQL (server). |
| `core` | `SiteSettings` (singleton: ticket price), scope helpers (`core/scope.py`), role decorators (`core/permissions.py`), template tags, language switching, shared utils (phone normalisation, pagination). |
| `accounts` | Custom `User` (role + parent + panchayat), `Panchayat`, login/logout, hierarchical account creation, password reset by parent, panchayat management. |
| `tickets` | `Ticket` (one row per printed ticket, 30,000), `TicketAllocation` (one continuous range per user), allocation service + range picker UI, ticket list/detail, `init_tickets` command. |
| `collection` | `Recipient`, `Collection`; atomic automatic ticket assignment service; edit; WhatsApp receipt builder. |
| `notifications` | In-app allocation notifications. |
| `dashboard` | Role dashboards (all numbers computed from the DB). |
| `search` | Scoped search by ticket / name / phone / WhatsApp / house number. |
| `reports` | Excel (openpyxl) and PDF (reportlab) exports, scoped by role. |

Business logic lives in `services.py` modules; views only parse requests, call services and render.
Views are function-based throughout.

## 2. Hierarchy and data model

```
User(role, parent -> User, panchayat -> Panchayat, unit_name, language)
  SUPER_ADMIN (parent NULL)
    ADMIN (parent = super admin)
      PANCHAYAT_COORDINATOR (parent = admin, panchayat required)
        UNIT_COORDINATOR (parent = panchayat coordinator, panchayat = parent's panchayat, unit_name)

Panchayat(admin -> User, name, name_key)          unique (admin, name_key)  -> duplicate-safe
TicketAllocation(user 1:1, allocated_by, start_number, end_number)   one range per user
Ticket(number unique, status, admin, panchayat, panchayat_coordinator, unit_coordinator, distributed_at)
Recipient(unit_coordinator, name, phone, whatsapp, house_number, address)
Collection(ticket 1:1, recipient, unit_coordinator, amount, payment_method,
           transaction_reference, collected_on, submission_key, created_at, updated_at)
Notification(recipient, sender, start_number, end_number, is_read, created_at)
SiteSettings(ticket_price)  singleton
```

### Why a row per ticket
* Reliable ticket-level status (`available` / `distributed`) and a **denormalised allocation path** on every ticket
  (`admin`, `panchayat`, `panchayat_coordinator`, `unit_coordinator`).
* `TicketAllocation` stores the range per user (for the range picker, notifications, display).
* Overlap prevention is enforced at row level: allocation is a conditional
  `UPDATE ticket SET admin_id=… WHERE number BETWEEN a AND b AND admin_id IS NULL`
  and the number of updated rows must equal the range size, otherwise the transaction is rolled back.
  This is safe on PostgreSQL (READ COMMITTED re-evaluates the WHERE clause after a concurrent commit) and SQLite.
* DB constraints: unique ticket number, check constraints on a valid allocation path
  (`unit ⇒ panchayat coordinator ⇒ admin + panchayat`), `distributed ⇒ unit coordinator`,
  `Collection.ticket` is one-to-one (a ticket can be distributed only once),
  `UPI ⇒ transaction reference`, `amount > 0`, one range per user (1:1), `start <= end`.

### Concurrency
* Every allocation / distribution runs in `transaction.atomic()`.
* Allocation locks the allocator's `User` row (`SELECT … FOR UPDATE` on PostgreSQL).
* Distribution locks the unit coordinator's `TicketAllocation` row (serialises that unit's entries), picks the lowest
  available ticket numbers, flips them with a conditional `UPDATE … WHERE status='available'` and verifies the row count.
* SQLite is configured with `transaction_mode = IMMEDIATE` so write transactions are serialised and never upgrade
  from read to write mid-transaction. PostgreSQL correctness does **not** rely on this.
* Duplicate form submission: a hidden `submission_key` (UUID) is checked inside the locked transaction; the submit button
  is also disabled client-side.

## 3. Scope / access control (`core/scope.py`)

| Role | Tickets | Collections / Recipients | Users |
|---|---|---|---|
| Super Admin | all | all | all |
| Admin | `ticket.admin = me` | tickets in my branch | me, my PCs, UCs below them |
| Area Coordinator | `ticket.panchayat = my panchayat` | whole panchayat (all PCs + UCs) | PCs and UCs of my panchayat |
| Unit Coordinator | `ticket.unit_coordinator = me` | own only | me |

Every view applies a role decorator **and** queries through the scope helpers; object lookups use scoped querysets
(`get_object_or_404(scoped_qs, pk=…)`), which prevents IDOR. Mutating actions additionally check direct parent
ownership (`target.parent_id == request.user.id`).

## 4. Ambiguities found and the defaults chosen

The requirements are explicit that business rules must not be invented silently. These points were ambiguous; the
default chosen is the *least invasive* reading, and each is isolated in one place so it is easy to change.

1. **Panchayat ownership** – a Panchayat is created by, and belongs to, exactly one Admin (Admins can only pick their own
   panchayats). Name uniqueness (case/whitespace-insensitive) is per Admin. Two Admins may each have a panchayat with the
   same name; they are separate records because Admin branches are isolated.
2. **Same-panchayat peers: view vs manage** – all PCs of a panchayat can *view* everything in the panchayat. *Managing*
   (password reset, ticket allocation) is limited to a PC's own Unit Coordinators, because a UC's range is carved from its
   parent PC's range and parent-child links are fixed.
3. **Unit name** – the receipt needs a "Unit" name, so a Unit Coordinator account has a mandatory `unit_name`.
4. **Amount** – because all tickets share one fixed price and part-payment is forbidden, the amount field is
   pre-filled with the configured price and the server rejects any other value. The price is **snapshotted** on each
   collection, so a later price change affects only new entries. Entries are blocked until the Super Admin sets a price.
5. **Multiple tickets for one recipient** – the entry form has a "number of tickets" field (default 1). N tickets are
   assigned sequentially, each with its own `Collection` row linked to one `Recipient`; the payment details apply to all.
   An existing recipient can be reused through "Add ticket" on the recipient page. One WhatsApp button is shown per ticket
   (the ticket serial is the receipt reference).
6. **Editing** – a Unit Coordinator can edit recipient details, payment method / reference and date of their own
   records, never the ticket number or amount. Recipient details are shared by all tickets of that recipient.
7. **Phone numbers** – Indian 10-digit mobiles are accepted (normalised to `+91…`); other countries (many supporters are
   abroad) must be entered with `+<country code>`.
8. **Collection date** – must not be in the future.
9. **Undistributed-ticket alerts** – listed per subordinate that still holds undistributed tickets, plus the pool not yet
   allocated to subordinates. No arbitrary percentage thresholds are invented.
10. **Sessions** – cookie lifetime of one year, refreshed on every request (the longest practical "no inactivity logout").
11. **PDF** – generated with ReportLab, which cannot shape complex scripts; Malayalam text is rendered with a bundled
    Noto Sans Malayalam font but conjunct glyphs may not be perfect. Excel exports are exact. PDF headings are English.
12. **Django admin is not installed** so that no back door bypasses the hierarchy and the "no delete/reassign/deactivate" rules.
13. **Initial allocation** – "ranges remain fixed": a user can be allocated exactly once; there is no edit/transfer UI.
    Allocation to a subordinate can be done at any time after that subordinate is created (new coordinators can be added later).

## 5. Implementation phases

1. Skeleton, settings (SQLite / PostgreSQL), core utilities, accounts models.
2. Login, account creation, password reset, panchayats.
3. Tickets, allocation service + range-picker UI, notifications.
4. Recipients / collections, automatic ticket assignment, editing, WhatsApp receipts, ticket price.
5. Dashboards, search, ticket lists.
6. Excel / PDF reports.
7. English + Malayalam translations, language switch preserving form data.
8. Automated tests (incl. concurrency).
9. Documentation, env examples, PostgreSQL test procedure.
