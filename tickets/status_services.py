"""Read-only Ticket Status queries for Super Admin, Admin, and Area Coordinators."""
from decimal import Decimal

from django.db.models import Count, Q, Sum

from accounts.models import Role
from collection.models import SubmissionStatus
from core.scope import collections_for, panchayats_for, submissions_for, tickets_for, units_for, users_for
from tickets.models import TicketStatus
from tickets.services import books_text_for

ZERO = Decimal("0")


def _count_map(qs, key_field, filter_q=None):
    """Return ``{key: count}`` for a queryset grouped by ``key_field``."""
    agg = Count("id", filter=filter_q) if filter_q else Count("id")
    return {
        row[key_field]: row["c"]
        for row in qs.filter(**{f"{key_field}__isnull": False}).order_by().values(key_field).annotate(c=agg)
    }


def panchayat_status_rows(user, q=""):
    """Aggregated ticket, coordinator, ward, and money status for every visible Panchayat."""
    panchayats = panchayats_for(user).order_by("name")
    if q:
        panchayats = panchayats.filter(name__icontains=q)
    panchayat_list = list(panchayats)
    if not panchayat_list:
        return []

    ids = [p.pk for p in panchayat_list]
    ac_counts = _count_map(users_for(user, Role.PANCHAYAT).filter(panchayat_id__in=ids), "panchayat_id")
    uc_counts = _count_map(users_for(user, Role.UNIT).filter(panchayat_id__in=ids), "panchayat_id")
    ward_counts = _count_map(units_for(user).filter(panchayat_id__in=ids), "panchayat_id")

    ticket_stats = {
        row["panchayat_id"]: row
        for row in tickets_for(user)
        .filter(panchayat_id__in=ids)
        .order_by()
        .values("panchayat_id")
        .annotate(
            books_allocated=Count("book", distinct=True),
            coupons_allocated=Count("number"),
            coupons_distributed=Count("number", filter=Q(status=TicketStatus.DISTRIBUTED)),
        )
    }
    amount_stats = {
        row["ticket__panchayat_id"]: row["total"] or ZERO
        for row in collections_for(user)
        .filter(ticket__panchayat_id__in=ids)
        .order_by()
        .values("ticket__panchayat_id")
        .annotate(total=Sum("amount"))
    }
    submitted_stats = {
        row["unit_coordinator__panchayat_id"]: row["total"] or ZERO
        for row in submissions_for(user)
        .filter(status=SubmissionStatus.APPROVED, unit_coordinator__panchayat_id__in=ids)
        .order_by()
        .values("unit_coordinator__panchayat_id")
        .annotate(total=Sum("amount"))
    }

    rows = []
    for p in panchayat_list:
        t = ticket_stats.get(p.pk, {})
        allocated = t.get("coupons_allocated", 0)
        distributed = t.get("coupons_distributed", 0)
        collected = amount_stats.get(p.pk, ZERO)
        submitted = submitted_stats.get(p.pk, ZERO)
        rows.append(
            {
                "panchayat": p,
                "area_coordinator_count": ac_counts.get(p.pk, 0),
                "unit_coordinator_count": uc_counts.get(p.pk, 0),
                "ward_count": ward_counts.get(p.pk, 0),
                "books_allocated": t.get("books_allocated", 0),
                "coupons_allocated": allocated,
                "coupons_distributed": distributed,
                "coupons_remaining": allocated - distributed,
                "amount_collected": collected,
                "amount_submitted": submitted,
                "amount_pending": collected - submitted,
            }
        )
    return rows


def _area_coordinator_rows(user, panchayat):
    """Per-Area-Coordinator coupon and collection breakdown within ``panchayat``."""
    acs = list(
        users_for(user, Role.PANCHAYAT)
        .filter(panchayat=panchayat)
        .select_related("parent")
        .order_by("full_name", "username")
    )
    if not acs:
        return []

    ac_ids = [ac.pk for ac in acs]
    books_map = books_text_for(acs)
    ticket_stats = {
        row["panchayat_coordinator_id"]: row
        for row in tickets_for(user)
        .filter(panchayat=panchayat, panchayat_coordinator_id__in=ac_ids)
        .order_by()
        .values("panchayat_coordinator_id")
        .annotate(
            books_count=Count("book", distinct=True),
            allocated=Count("number"),
            assigned_down=Count("number", filter=Q(unit_coordinator__isnull=False)),
            distributed=Count("number", filter=Q(status=TicketStatus.DISTRIBUTED)),
        )
    }
    amount_stats = {
        row["ticket__panchayat_coordinator_id"]: row["total"] or ZERO
        for row in collections_for(user)
        .filter(ticket__panchayat=panchayat, ticket__panchayat_coordinator_id__in=ac_ids)
        .order_by()
        .values("ticket__panchayat_coordinator_id")
        .annotate(total=Sum("amount"))
    }

    rows = []
    for ac in acs:
        t = ticket_stats.get(ac.pk, {})
        allocated = t.get("allocated", 0)
        assigned_down = t.get("assigned_down", 0)
        distributed = t.get("distributed", 0)
        rows.append(
            {
                "obj": ac,
                "books_count": t.get("books_count", 0),
                "books_text": books_map.get(ac.pk, ""),
                "coupons_allocated": allocated,
                "coupons_assigned_down": assigned_down,
                "coupons_unassigned": allocated - assigned_down,
                "coupons_distributed": distributed,
                "coupons_remaining": allocated - distributed,
                "amount_collected": amount_stats.get(ac.pk, ZERO),
            }
        )
    return rows


def _unit_coordinator_rows(user, panchayat, *, unit_id=None, q=""):
    """Per-Unit-Coordinator coupon and collection breakdown within ``panchayat``."""
    qs = (
        users_for(user, Role.UNIT)
        .filter(panchayat=panchayat)
        .select_related("unit", "parent", "panchayat")
        .order_by("unit_name", "full_name", "username")
    )
    if unit_id:
        qs = qs.filter(unit_id=unit_id)
    if q:
        qs = qs.filter(Q(full_name__icontains=q) | Q(username__icontains=q) | Q(unit_name__icontains=q))
    ucs = list(qs)
    if not ucs:
        return []

    uc_ids = [uc.pk for uc in ucs]
    books_map = books_text_for(ucs)
    ticket_stats = {
        row["unit_coordinator_id"]: row
        for row in tickets_for(user)
        .filter(panchayat=panchayat, unit_coordinator_id__in=uc_ids)
        .order_by()
        .values("unit_coordinator_id")
        .annotate(
            books_count=Count("book", distinct=True),
            allocated=Count("number"),
            submitted=Count("number", filter=Q(status=TicketStatus.DISTRIBUTED)),
        )
    }
    amount_stats = {
        row["unit_coordinator_id"]: row["total"] or ZERO
        for row in collections_for(user)
        .filter(unit_coordinator_id__in=uc_ids)
        .order_by()
        .values("unit_coordinator_id")
        .annotate(total=Sum("amount"))
    }

    rows = []
    for uc in ucs:
        t = ticket_stats.get(uc.pk, {})
        allocated = t.get("allocated", 0)
        submitted = t.get("submitted", 0)
        rows.append(
            {
                "obj": uc,
                "books_count": t.get("books_count", 0),
                "books_text": books_map.get(uc.pk, ""),
                "coupons_allocated": allocated,
                "coupons_submitted": submitted,
                "coupons_remaining": allocated - submitted,
                "amount_collected": amount_stats.get(uc.pk, ZERO),
            }
        )
    return rows


def panchayat_status_detail(user, panchayat, *, unit_id=None, q=""):
    """Full status summary, wards, Area Coordinators, and Unit Coordinators for ``panchayat``."""
    wards = list(
        units_for(user)
        .filter(panchayat=panchayat)
        .annotate(coordinator_count=Count("coordinators"))
        .order_by("name")
    )
    ac_count = users_for(user, Role.PANCHAYAT).filter(panchayat=panchayat).count()
    uc_count = users_for(user, Role.UNIT).filter(panchayat=panchayat).count()

    t = tickets_for(user).filter(panchayat=panchayat).aggregate(
        books_allocated=Count("book", distinct=True),
        coupons_allocated=Count("number"),
        coupons_distributed=Count("number", filter=Q(status=TicketStatus.DISTRIBUTED)),
    )
    collected = collections_for(user).filter(ticket__panchayat=panchayat).aggregate(total=Sum("amount"))["total"] or ZERO
    submitted = (
        submissions_for(user)
        .filter(status=SubmissionStatus.APPROVED, unit_coordinator__panchayat=panchayat)
        .aggregate(total=Sum("amount"))["total"]
        or ZERO
    )
    allocated = t["coupons_allocated"] or 0
    distributed = t["coupons_distributed"] or 0

    return {
        "summary": {
            "area_coordinator_count": ac_count,
            "unit_coordinator_count": uc_count,
            "ward_count": len(wards),
            "books_allocated": t["books_allocated"] or 0,
            "coupons_allocated": allocated,
            "coupons_distributed": distributed,
            "coupons_remaining": allocated - distributed,
            "amount_collected": collected,
            "amount_submitted": submitted,
            "amount_pending": collected - submitted,
        },
        "wards": wards,
        "area_coordinators": _area_coordinator_rows(user, panchayat),
        "unit_coordinators": _unit_coordinator_rows(user, panchayat, unit_id=unit_id, q=q),
    }
