"""Dashboard statistics. Every number comes from the database, scoped to the viewer."""
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils.translation import gettext_lazy as _

from accounts.models import Panchayat, Role, User
from core.models import SiteSettings
from collection.models import Collection, MoneySubmission, Recipient, SubmissionStatus
from core.scope import collections_for, submissions_for, tickets_for, users_for
from tickets.models import Ticket, TicketStatus
from tickets.services import books_text_for

DISTRIBUTED = TicketStatus.DISTRIBUTED

# Highest tier first so each Unit Coordinator is placed in their highest achieved club.
CLUB_TIERS = (
    {"key": "diamond", "name": _("Diamond Club"), "min_amount": Decimal("30000"), "label": "₹30,000+"},
    {"key": "platinum", "name": _("Platinum Club"), "min_amount": Decimal("25000"), "label": "₹25,000+"},
    {"key": "ruby", "name": _("Ruby Club"), "min_amount": Decimal("20000"), "label": "₹20,000+"},
    {"key": "gold", "name": _("Gold Club"), "min_amount": Decimal("15000"), "label": "₹15,000+"},
    {"key": "silver", "name": _("Silver Club"), "min_amount": Decimal("10000"), "label": "₹10,000+"},
)


def pct(part, whole):
    return round(part * 100 / whole, 1) if whole else 0.0


ZERO = Decimal("0")

# Where a performance row's key lives on a MoneySubmission (the submitting Unit Coordinator's chain).
SUBMISSION_PATH = {
    "admin": "admin",
    "panchayat": "unit_coordinator__panchayat",
    "panchayat_coordinator": "unit_coordinator__parent",
    "unit_coordinator": "unit_coordinator",
}


def money_totals(submissions):
    """``{"submitted": approved money, "awaiting": requests not yet decided}`` for a submission queryset."""
    rows = {r["status"]: r["t"] for r in submissions.order_by().values("status").annotate(t=Sum("amount"))}
    return {
        "submitted": rows.get(SubmissionStatus.APPROVED, ZERO),
        "awaiting": rows.get(SubmissionStatus.PENDING, ZERO),
    }


def totals(tickets, collections, *, allocated=None, submissions=None):
    """Headline numbers for a ticket queryset (plus submitted / pending money when ``submissions`` is given)."""
    stats = tickets.aggregate(
        allocated=Count("number"),
        distributed=Count("number", filter=Q(status=DISTRIBUTED)),
    )
    allocated = stats["allocated"] if allocated is None else allocated
    distributed = stats["distributed"]
    amount = collections.aggregate(total=Sum("amount"))["total"] or Decimal("0")
    out = {
        "allocated": allocated,
        "distributed": distributed,
        "remaining": allocated - distributed,
        "amount": amount,
        "percent": pct(distributed, allocated),
    }
    if submissions is not None:
        money = money_totals(submissions)
        out.update(submitted=money["submitted"], awaiting=money["awaiting"], pending_money=amount - money["submitted"])
    return out


def performance(tickets, collections, field, next_field=None, submissions=None):
    """Per ``field`` (admin / panchayat / panchayat_coordinator / unit_coordinator) rollup.

    ``unassigned`` counts tickets held at this level but not yet allocated to ``next_field``.
    """
    aggregates = {
        "allocated": Count("number"),
        "distributed": Count("number", filter=Q(status=DISTRIBUTED)),
    }
    if next_field:
        aggregates["unassigned"] = Count("number", filter=Q(**{f"{next_field}__isnull": True}))
    ticket_rows = {
        row[field]: row
        for row in tickets.filter(**{f"{field}__isnull": False}).order_by().values(field).annotate(**aggregates)
    }
    amount_rows = {
        row[f"ticket__{field}"]: row["amount"]
        for row in collections.filter(**{f"ticket__{field}__isnull": False})
        .order_by()
        .values(f"ticket__{field}")
        .annotate(amount=Sum("amount"))
    }
    submitted_rows = {}
    if submissions is not None:
        path = SUBMISSION_PATH[field]
        submitted_rows = {
            row[path]: row["amount"]
            for row in submissions.filter(status=SubmissionStatus.APPROVED, **{f"{path}__isnull": False})
            .order_by().values(path).annotate(amount=Sum("amount"))
        }
    if field == "panchayat":
        objs = Panchayat.objects.in_bulk(ticket_rows.keys())
    else:
        objs = User.objects.select_related("panchayat", "parent").in_bulk(ticket_rows.keys())
    rows = []
    for key, row in ticket_rows.items():
        allocated, distributed = row["allocated"], row["distributed"]
        rows.append(
            {
                "obj": objs.get(key),
                "allocated": allocated,
                "distributed": distributed,
                "remaining": allocated - distributed,
                "unassigned": row.get("unassigned", 0),
                "amount": amount_rows.get(key, Decimal("0")),
                "submitted": submitted_rows.get(key, ZERO),
                "pending_money": amount_rows.get(key, ZERO) - submitted_rows.get(key, ZERO),
                "percent": pct(distributed, allocated),
            }
        )
    rows.sort(key=lambda r: (str(r["obj"]).lower() if r["obj"] else ""))
    return rows


def top_rows(rows, n=5):
    """Best ``n`` rows by tickets distributed (ties: amount collected). Zero-sales rows are left out.

    Each row gets ``bar`` – its width as a percentage of the leader, for the bar chart.
    """
    ranked = sorted(
        (r for r in rows if r["obj"] and r["distributed"] > 0),
        key=lambda r: (-r["distributed"], -r["amount"], str(r["obj"]).lower()),
    )[:n]
    best = ranked[0]["distributed"] if ranked else 0
    return [dict(r, bar=round(r["distributed"] * 100 / best, 1), rank=i) for i, r in enumerate(ranked, 1)]


def top_recipients(collections, n=5):
    """Top ``n`` recipients by coupons bought (ties: total amount)."""
    agg = list(
        collections.order_by()
        .values("recipient_id")
        .annotate(distributed=Count("ticket_id"), amount=Sum("amount"))
        .order_by("-distributed", "-amount")[:n]
    )
    if not agg:
        return []
    recipients = Recipient.objects.select_related("unit_coordinator__panchayat").in_bulk(
        [r["recipient_id"] for r in agg]
    )
    best = agg[0]["distributed"] or 0
    rows = []
    for i, row in enumerate(agg, 1):
        rcp = recipients.get(row["recipient_id"])
        if not rcp:
            continue
        rows.append(
            {
                "obj": rcp,
                "distributed": row["distributed"],
                "amount": row["amount"] or ZERO,
                "bar": round(row["distributed"] * 100 / best, 1) if best else 0.0,
                "rank": i,
            }
        )
    return rows


def _empty_users(user, role, rows, field):
    """Include accounts of ``role`` that hold no tickets yet (so they appear with zeros)."""
    present = {r["obj"].pk for r in rows if r["obj"]}
    extra = users_for(user, role).exclude(pk__in=present).select_related("panchayat", "parent")
    for obj in extra:
        rows.append({"obj": obj, "allocated": 0, "distributed": 0, "remaining": 0, "unassigned": 0, "amount": Decimal("0"),
                     "submitted": ZERO, "pending_money": ZERO, "percent": 0.0})
    rows.sort(key=lambda r: str(r["obj"]).lower())
    return rows


def alerts(unit_rows, pc_rows=None):
    """Undistributed ticket alerts: units still holding tickets, plus tickets not yet handed down."""
    out = {
        "units": sorted([r for r in unit_rows if r["remaining"] > 0], key=lambda r: -r["remaining"]),
        "unassigned_pc": [],
    }
    if pc_rows:
        out["unassigned_pc"] = [r for r in pc_rows if r["unassigned"] > 0]
    return out


def unit_clubs(viewer=None):
    """Group all Unit Coordinators into collection clubs (Silver 10k+ .. Diamond 30k+).

    Visible to every authenticated user in the application. Each coordinator is placed
    in their highest achieved club.
    """
    totals_qs = (
        Collection.objects.filter(unit_coordinator__role=Role.UNIT)
        .order_by()
        .values("unit_coordinator")
        .annotate(amount=Sum("amount"), coupons=Count("ticket_id"))
        .filter(amount__gte=CLUB_TIERS[-1]["min_amount"])
    )
    rows_by_id = {row["unit_coordinator"]: row for row in totals_qs}
    users = User.objects.select_related("panchayat").in_bulk(rows_by_id.keys())

    buckets = {t["key"]: [] for t in CLUB_TIERS}
    viewer_id = getattr(viewer, "pk", None)
    for uid, row in rows_by_id.items():
        u = users.get(uid)
        if not u:
            continue
        amt = row["amount"] or ZERO
        for tier in CLUB_TIERS:
            if amt >= tier["min_amount"]:
                buckets[tier["key"]].append(
                    {
                        "obj": u,
                        "amount": amt,
                        "coupons": row["coupons"],
                        "is_self": uid == viewer_id,
                    }
                )
                break

    tiers = []
    total_members = 0
    for tier in CLUB_TIERS:
        members = sorted(
            buckets[tier["key"]],
            key=lambda m: (-m["amount"], -m["coupons"], str(m["obj"]).lower()),
        )
        total_members += len(members)
        tiers.append(
            {
                "key": tier["key"],
                "name": tier["name"],
                "min_amount": tier["min_amount"],
                "label": tier["label"],
                "members": members,
                "count": len(members),
            }
        )

    my_club = None
    if viewer is not None and getattr(viewer, "role", None) == Role.UNIT:
        my_amount = (
            Collection.objects.filter(unit_coordinator_id=viewer.pk).aggregate(t=Sum("amount"))["t"]
            or ZERO
        )
        current_tier = None
        next_tier = None
        for idx, tier in enumerate(CLUB_TIERS):
            if my_amount >= tier["min_amount"]:
                current_tier = tier
                next_tier = CLUB_TIERS[idx - 1] if idx > 0 else None
                break
        if current_tier is None:
            next_tier = CLUB_TIERS[-1]
        my_club = {
            "amount": my_amount,
            "tier": current_tier,
            "next_tier": next_tier,
            "needed": (next_tier["min_amount"] - my_amount) if next_tier else ZERO,
        }

    return {"tiers": tiers, "total_members": total_members, "my_club": my_club}


def build_dashboard(user, as_admin=False):
    """Return the context for ``user``'s dashboard (role specific, scoped)."""
    is_admin_view = user.role in (Role.SUPER_ADMIN, Role.ADMIN) or (as_admin and getattr(user, "has_admin_readonly", False))
    if is_admin_view:
        tickets = Ticket.objects.all()
        collections = Collection.objects.all()
        subs = MoneySubmission.objects.all()
    else:
        tickets = tickets_for(user)
        collections = collections_for(user)
        subs = submissions_for(user)
    ctx = {"role": Role.ADMIN if (as_admin and getattr(user, "has_admin_readonly", False)) else user.role}

    if is_admin_view:
        # Admins are not part of any panchayat: like the Super Admin they see every ticket.
        total = SiteSettings.current_total()
        to_admins = tickets.filter(admin__isnull=False).count()
        t = totals(tickets.filter(admin__isnull=False), collections, allocated=to_admins, submissions=subs)
        distributed = t["distributed"]
        ctx.update(
            unassigned_to_pc=tickets.filter(admin__isnull=False, panchayat_coordinator__isnull=True).count(),
            total=total,
            allocated_to_admins=to_admins,
            unallocated=total - to_admins,
            distributed=distributed,
            undistributed=total - distributed,
            amount=t["amount"],
            submitted=t["submitted"],
            awaiting=t["awaiting"],
            pending_money=t["pending_money"],
            percent=pct(distributed, total),
            admin_rows=_empty_users(user, Role.ADMIN, performance(tickets, collections, "admin", "panchayat_coordinator", subs), "admin"),
            panchayat_rows=performance(tickets, collections, "panchayat", None, subs),
            pc_rows=performance(tickets, collections, "panchayat_coordinator", "unit_coordinator", subs),
            unit_rows=performance(tickets, collections, "unit_coordinator", None, subs),
        )
        ctx["alerts"] = alerts(ctx["unit_rows"], ctx["pc_rows"])
        ctx["alerts"]["unallocated_admin"] = total - to_admins
        ctx["total_pc_count"] = User.objects.filter(role=Role.PANCHAYAT).count()
        ctx["total_unit_count"] = User.objects.filter(role=Role.UNIT).count()
        if user.role == Role.ADMIN:  # requests addressed to this Admin and still undecided
            ctx["to_approve"] = subs.filter(admin_id=user.pk, status=SubmissionStatus.PENDING).count()
            my_pc_count = User.objects.filter(role=Role.PANCHAYAT, parent_id=user.pk).count()
            my_unit_count = User.objects.filter(role=Role.UNIT, parent__parent_id=user.pk).count()
            ctx["my_pc_count"] = my_pc_count
            ctx["my_unit_count"] = my_unit_count
            ctx["my_subordinates_count"] = my_pc_count + my_unit_count
            ctx["my_subordinates_sub"] = _("Area Coordinators: %(pc)s · Unit Coordinators: %(unit)s") % {
                "pc": my_pc_count,
                "unit": my_unit_count,
            }
        ctx["top_pc"] = top_rows(ctx["pc_rows"])
        ctx["top_units"] = top_rows(ctx["unit_rows"])
    elif user.role == Role.PANCHAYAT:
        t = totals(tickets, collections, submissions=subs)
        ctx.update(t)
        pc_rows = _empty_users(user, Role.PANCHAYAT, performance(tickets, collections, "panchayat_coordinator", "unit_coordinator", subs), "panchayat_coordinator")
        unit_rows = _empty_users(user, Role.UNIT, performance(tickets, collections, "unit_coordinator", None, subs), "unit_coordinator")
        my_unit_count = User.objects.filter(role=Role.UNIT, parent_id=user.pk).count()
        panchayat_unit_count = User.objects.filter(role=Role.UNIT, panchayat_id=user.panchayat_id).count()
        ctx.update(
            panchayat=user.panchayat,
            pc_rows=pc_rows,
            unit_rows=unit_rows,
            my_books=books_text_for([user]).get(user.pk, ""),
            my_unit_count=my_unit_count,
            panchayat_unit_count=panchayat_unit_count,
            my_unit_sub=_("In panchayat: %(n)s") % {"n": panchayat_unit_count},
        )
        ctx["alerts"] = alerts(unit_rows, [r for r in pc_rows if r["obj"] and r["obj"].pk == user.pk])
        ctx["recent_recipients"] = (
            collections.select_related("recipient", "ticket", "unit_coordinator").order_by("-created_at", "-ticket_id")[:10]
        )
    else:  # Unit Coordinator – their own data + constituency top 10 rankings
        t = totals(tickets, collections, submissions=subs)
        ctx.update(t)
        ctx["my_books"] = books_text_for([user]).get(user.pk, "")
        ctx["recent_collections"] = collections.select_related("recipient", "ticket").order_by("-created_at", "-ticket_id")[:10]
        all_tickets = Ticket.objects.all()
        all_collections = Collection.objects.all()
        unit_rows = performance(all_tickets, all_collections, "unit_coordinator")
        panchayat_rows = performance(all_tickets, all_collections, "panchayat")
        ctx["top_units"] = top_rows(unit_rows, n=10)
        ctx["top_panchayats"] = top_rows(panchayat_rows, n=10)
    ctx["top_recipients"] = top_recipients(collections, n=5)
    ctx["clubs"] = unit_clubs(user)
    return ctx
