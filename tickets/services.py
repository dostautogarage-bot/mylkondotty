"""Coupon books: generation, assignment down the hierarchy and availability tracking.

Coupons are numbered 00001..total and grouped in *books* of ``BOOK_SIZE`` (50) consecutive
coupons: book 1 = 00001-00050, book 2 = 00051-00100, ... Books are assigned down the chain
Super Admin -> Admin -> Area Coordinator -> Unit Coordinator; a Unit Coordinator may then issue
any available coupon of the books they hold, in any order.

Safety model
------------
* All work happens in ``transaction.atomic()``.
* The acting user's row is locked with ``SELECT ... FOR UPDATE`` (PostgreSQL; a no-op on SQLite,
  where ``transaction_mode=IMMEDIATE`` serialises writers).
* The coupon rows themselves are claimed with a *conditional* UPDATE
  (``... WHERE book IN (...) AND <holder> AND <next level> IS NULL``) and the number of
  affected rows must equal the number of coupons requested. If anything was already assigned
  (double assignment, concurrent request) the transaction is rolled back. This does not depend
  on SQLite's locking behaviour.
"""
from django.db import transaction
from django.db.models import Count, Max, Min, Q
from django.utils.translation import gettext as _

from accounts.models import CHILD_ROLE, Role, User
from core.exceptions import ServiceError
from core.models import SiteSettings
from core.scope import manageable_users
from core.utils import format_books, format_ticket
from notifications.models import Notification

from .models import BOOK_SIZE, Ticket, TicketStatus, book_of

# role -> (field naming who *holds* the coupons at that level, field naming the next level down)
LEVELS = {
    Role.SUPER_ADMIN: (None, "admin"),
    Role.ADMIN: ("admin", "panchayat_coordinator"),
    Role.PANCHAYAT: ("panchayat_coordinator", "unit_coordinator"),
    Role.UNIT: ("unit_coordinator", None),
}


def total_tickets():
    return SiteSettings.current_total()


def book_count():
    return total_tickets() // BOOK_SIZE


def book_range(book):
    """``(first, last)`` coupon number of ``book``."""
    return (book - 1) * BOOK_SIZE + 1, book * BOOK_SIZE


# ------------------------------------------------------------------ generation / total
def _generate(total):
    """Create every missing coupon row up to ``total`` (idempotent). Returns the number created."""
    existing = set(Ticket.objects.filter(number__lte=total).values_list("number", flat=True))
    missing = [Ticket(number=n, book=book_of(n)) for n in range(1, total + 1) if n not in existing]
    Ticket.objects.bulk_create(missing, batch_size=2000)
    return len(missing)


def initialize_tickets():
    """Create the coupon rows for the configured total (idempotent). Returns the number created."""
    return _generate(total_tickets())


@transaction.atomic
def set_total_coupons(actor, total):
    """Admin / Super Admin configure the total number of coupons (a whole number of books).

    Raising the total generates the new books; lowering it only removes books that have not been
    assigned to anybody yet. Returns ``(created, removed)``.
    """
    if actor.role not in (Role.SUPER_ADMIN, Role.ADMIN):
        raise ServiceError(_("You cannot change the number of coupons."), code="forbidden")
    try:
        total = int(total)
    except (TypeError, ValueError):
        raise ServiceError(_("Enter a valid number of coupons."))
    if total < BOOK_SIZE or total % BOOK_SIZE:
        raise ServiceError(
            _("The total must be a multiple of %(n)s (one book = %(n)s coupons).") % {"n": BOOK_SIZE}
        )
    SiteSettings.load()
    site = SiteSettings.objects.select_for_update().get(pk=1)
    removed = 0
    if total < site.total_coupons:
        extra = Ticket.objects.filter(number__gt=total)
        if extra.filter(admin__isnull=False).exists():
            raise ServiceError(
                _("Some coupons above %(n)s are already assigned. Release those books before lowering the total.")
                % {"n": format_ticket(total)},
                code="assigned",
            )
        removed = extra.count()
        extra.delete()
    site.total_coupons = total
    site.save(update_fields=["total_coupons", "updated_at"])
    return _generate(total), removed


# ------------------------------------------------------------------ queries
def _owned_qs(user):
    """Every coupon ``user`` currently holds at its own level."""
    if user.role == Role.SUPER_ADMIN:
        return Ticket.objects.all()
    holder, _next = LEVELS[user.role]
    return Ticket.objects.filter(**{f"{holder}_id": user.pk})


def assignable_book_counts(allocator):
    """``{book: free coupons}`` for the books in which ``allocator`` holds coupons not yet passed on.

    Normally a free book has all ``BOOK_SIZE`` coupons free; a book that was only partly handed out
    before books existed (legacy ranges) is offered with the coupons that remain.
    """
    next_field = LEVELS[allocator.role][1]
    if next_field is None:
        return {}
    rows = (
        _owned_qs(allocator)
        .filter(**{f"{next_field}__isnull": True})
        .order_by()
        .values("book")
        .annotate(free=Count("number"))
        .order_by("book")
    )
    return {r["book"]: r["free"] for r in rows}


def assignable_books(allocator):
    """Book numbers ``allocator`` can still assign (sorted)."""
    return list(assignable_book_counts(allocator))


def held_book_numbers(user):
    """Distinct books of which ``user`` holds at least one coupon (sorted)."""
    if user.role == Role.SUPER_ADMIN:
        return []
    return list(_owned_qs(user).order_by("book").values_list("book", flat=True).distinct())


def books_text_for(users, allocator=None):
    """``{user pk: "1–10, 15"}`` of the books each of ``users`` holds (users without coupons are omitted).

    When ``allocator`` is given (and not Super Admin), only books allocated by ``allocator`` are included.
    """
    users = list(users)
    out = {}
    parent_field = LEVELS[allocator.role][0] if allocator and allocator.role != Role.SUPER_ADMIN else None
    for role in (Role.ADMIN, Role.PANCHAYAT, Role.UNIT):
        ids = [u.pk for u in users if u.role == role]
        field = LEVELS[role][0]
        if not ids:
            continue
        held = {}
        qs = Ticket.objects.filter(**{f"{field}_id__in": ids})
        if parent_field:
            qs = qs.filter(**{f"{parent_field}_id": allocator.pk})
        rows = qs.order_by().values_list(f"{field}_id", "book").distinct()
        for uid, book in rows:
            held.setdefault(uid, []).append(book)
        out.update({uid: format_books(books) for uid, books in held.items()})
    return out


def allocation_summary(allocator):
    """Counts and free books shown on the assignment screen for the allocator."""
    next_field = LEVELS[allocator.role][1]
    stats = _owned_qs(allocator).aggregate(
        owned=Count("number"), given=Count("number", filter=Q(**{f"{next_field}__isnull": False}))
    )
    books = assignable_books(allocator)
    return {
        "owned_count": stats["owned"],
        "given_count": stats["given"],
        "free_count": stats["owned"] - stats["given"],
        "free_books": books,
        "free_books_text": format_books(books),
        "total_books": len(held_book_numbers(allocator)) if allocator.role != Role.SUPER_ADMIN else book_count(),
    }


def book_rows(user):
    """Annotated per-book rows (a queryset of dicts) for the coupons ``user`` may see."""
    from core.scope import tickets_for

    return (
        tickets_for(user)
        .order_by()
        .values("book")
        .annotate(
            start=Min("number"),
            end=Max("number"),
            total=Count("number"),
            distributed=Count("number", filter=Q(status=TicketStatus.DISTRIBUTED)),
            admin_n=Count("admin"), admin_min=Min("admin"), admin_max=Max("admin"),
            pc_n=Count("panchayat_coordinator"), pc_min=Min("panchayat_coordinator"), pc_max=Max("panchayat_coordinator"),
            unit_n=Count("unit_coordinator"), unit_min=Min("unit_coordinator"), unit_max=Max("unit_coordinator"),
        )
        .order_by("book")
    )


def resolve_book_holders(rows):
    """Attach ``admin`` / ``pc`` / ``unit`` (a User, ``"mixed"`` or None) and ``available`` to each row."""
    rows = [dict(r) for r in rows]
    ids = set()
    for r in rows:
        for key in ("admin", "pc", "unit"):
            if r[f"{key}_n"] and r[f"{key}_min"] == r[f"{key}_max"]:
                ids.add(r[f"{key}_min"])
    users = User.objects.select_related("panchayat").in_bulk(ids)
    for r in rows:
        r["available"] = r["total"] - r["distributed"]
        for key in ("admin", "pc", "unit"):
            n = r[f"{key}_n"]
            if not n:
                r[key] = None
            elif r[f"{key}_min"] == r[f"{key}_max"] and n == r["total"]:
                r[key] = users.get(r[f"{key}_min"])
            else:
                r[key] = "mixed"
    return rows


def available_numbers_by_book(unit_user, max_books=20):
    """``[(book, [available numbers...])]`` for the coupons a Unit Coordinator may still issue."""
    out = {}
    rows = (
        Ticket.objects.filter(unit_coordinator_id=unit_user.pk, status=TicketStatus.AVAILABLE)
        .order_by("number")
        .values_list("book", "number")
    )
    for book, number in rows:
        out.setdefault(book, []).append(number)
    return list(out.items())[:max_books], len(out)


def subordinate_rows(allocator):
    """Direct subordinates of ``allocator`` with the books they hold and their distribution counts."""
    subs = list(manageable_users(allocator).select_related("panchayat").order_by("full_name"))
    field = LEVELS[allocator.role][1]
    parent_field = LEVELS[allocator.role][0]
    counts_qs = Ticket.objects.filter(**{f"{field}__isnull": False})
    if parent_field:
        counts_qs = counts_qs.filter(**{f"{parent_field}_id": allocator.pk})
    counts = {
        row[field]: row
        for row in counts_qs.order_by().values(field).annotate(
            allocated=Count("number"),
            distributed=Count("number", filter=Q(status=TicketStatus.DISTRIBUTED)),
        )
    }
    books = books_text_for(subs, allocator=allocator)
    rows = []
    for sub in subs:
        c = counts.get(sub.pk)
        rows.append(
            {
                "user": sub,
                "books": books.get(sub.pk, ""),
                "allocated": c["allocated"] if c else 0,
                "distributed": c["distributed"] if c else 0,
                "remaining": (c["allocated"] - c["distributed"]) if c else 0,
            }
        )
    return rows


# ------------------------------------------------------------------ assignment
def _clean_books(books):
    try:
        cleaned = sorted({int(b) for b in books})
    except (TypeError, ValueError):
        raise ServiceError(_("Enter valid book numbers."))
    if not cleaned:
        raise ServiceError(_("Select at least one book."))
    if cleaned[0] < 1 or cleaned[-1] > book_count():
        raise ServiceError(_("Book numbers must be between 1 and %(n)s.") % {"n": book_count()})
    return cleaned


@transaction.atomic
def assign_books(allocator, target_pk, books):
    """Give ``target`` whole books carved out of the books ``allocator`` holds and has not passed on.

    ``books=None`` means *every* book (coupon) the allocator still has unassigned. Coupons the allocator
    has already passed on are never part of that set, so earlier assignments are left untouched.
    Returns ``(books, coupon_count)``.
    """
    # Serialise concurrent assignments by the same allocator (row lock on PostgreSQL).
    allocator = User.objects.select_for_update().get(pk=allocator.pk)
    if allocator.role not in CHILD_ROLE:
        raise ServiceError(_("You are not allowed to assign coupons."))

    # Never trust the submitted id: the target must be a direct child of the allocator.
    target = manageable_users(allocator).filter(pk=target_pk).first()
    if target is None or target.role != CHILD_ROLE[allocator.role]:
        raise ServiceError(_("You cannot assign coupons to this account."), code="forbidden")

    available = assignable_book_counts(allocator)
    if books is None:
        books = sorted(available)
        if not books:
            raise ServiceError(_("You have no unassigned coupons to give."), code="unavailable")
    else:
        books = _clean_books(books)
    unavailable = [b for b in books if b not in available]
    if unavailable:
        raise ServiceError(
            _("These books are not available to assign: %(books)s.") % {"books": format_books(unavailable)},
            code="unavailable",
        )

    # The conditional UPDATE is the real guarantee against double assignment.
    next_field = LEVELS[allocator.role][1]
    free = Ticket.objects.filter(book__in=books, **{f"{next_field}__isnull": True})
    if allocator.role != Role.SUPER_ADMIN:
        free = free.filter(**{f"{LEVELS[allocator.role][0]}_id": allocator.pk})
    values = {next_field: target}
    if target.role == Role.PANCHAYAT:
        values["panchayat_id"] = target.panchayat_id
    expected = sum(available[b] for b in books)
    if free.update(**values) != expected:
        raise ServiceError(
            _("Some coupons in these books are not available (already assigned). Please try again."), code="conflict"
        )
    first, last = book_range(books[0])[0], book_range(books[-1])[1]
    Notification.objects.create(
        recipient=target, sender=allocator, start_number=first, end_number=last,
        books=format_books(books), coupon_count=expected,
    )
    return books, expected


@transaction.atomic
def release_books(actor, user_pk, books=None):
    """Take books back from a user so they can be assigned again (or the account deleted).

    Allowed for the Super Admin and for any allocator who can manage ``user_pk`` (releasing only
    the books held under ``actor``). A book is refused while its coupons have been passed further
    down (release the subordinates first) or, for Unit Coordinators, while any of its coupons has
    already been issued. ``books=None`` releases every eligible book the user holds.
    Returns ``(target, books, coupon_count)``.
    """
    target = User.objects.select_for_update().exclude(role=Role.SUPER_ADMIN).filter(pk=user_pk).first()
    if target is None or (actor.role != Role.SUPER_ADMIN and not manageable_users(actor).filter(pk=target.pk).exists()):
        raise ServiceError(_("You cannot release coupons from this account."), code="forbidden")
    holder, next_field = LEVELS[target.role]
    held = Ticket.objects.filter(**{f"{holder}_id": target.pk})
    if actor.role != Role.SUPER_ADMIN:
        held = held.filter(**{f"{LEVELS[actor.role][0]}_id": actor.pk})
    if books is None:
        books = list(held.order_by("book").values_list("book", flat=True).distinct())
    else:
        books = _clean_books(books)
    qs = held.filter(book__in=books)
    if not books or not qs.exists():
        raise ServiceError(_("This account has no coupons assigned."), code="no_allocation")
    if next_field and qs.filter(**{f"{next_field}__isnull": False}).exists():
        raise ServiceError(
            _("“%(u)s” has passed coupons on to its subordinates. Release their books first.") % {"u": target.full_name},
            code="has_downstream",
        )
    if target.role == Role.UNIT and qs.filter(status=TicketStatus.DISTRIBUTED).exists():
        raise ServiceError(
            _("“%(u)s” has already issued some of these coupons. Delete those collections first.")
            % {"u": target.full_name},
            code="distributed",
        )
    clear = {holder: None}
    if target.role == Role.PANCHAYAT:
        clear["panchayat"] = None
    count = qs.update(**clear)
    return target, books, count


def holds_coupons(user):
    """True while any coupon is still assigned to ``user`` (at any level)."""
    return Ticket.objects.filter(
        Q(admin_id=user.pk) | Q(panchayat_coordinator_id=user.pk) | Q(unit_coordinator_id=user.pk)
    ).exists()
