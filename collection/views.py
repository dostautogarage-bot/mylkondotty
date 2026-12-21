from decimal import Decimal

from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import get_language

from accounts.models import Role, Unit
from core.exceptions import ServiceError
from core.models import SiteSettings
from core.pagination import paginate
from core.permissions import role_required
from core.scope import collections_for, recipients_for, submissions_for, units_for

from tickets import services as tk_services

from . import services
from core.utils import safe_next

from .forms import (
    AddTicketForm, CollectionCreateForm, CollectionEditForm, MoneySubmissionForm, RecipientEditForm,
    SuperCollectionCreateForm,
)
from .models import Collection, MoneySubmission, Recipient, SubmissionStatus

ALL_ROLES = (Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT, Role.UNIT)


def _with_links(collections):
    """Attach WhatsApp links (active language + the other language) to each collection."""
    other = "ml" if (get_language() or "en").startswith("en") else "en"
    for c in collections:
        c.whatsapp_url = services.whatsapp_link(c)
        c.whatsapp_url_other = services.whatsapp_link(c, other)
    return collections, other


def _price_or_warn(request):
    price = SiteSettings.current_price()
    if price is None:
        messages.warning(request, _("The coupon price has not been set yet. Entries are disabled until the Super Admin sets it."))
    return price


@role_required(Role.UNIT, Role.SUPER_ADMIN)
def collection_create(request):
    price = _price_or_warn(request)
    is_super = request.user.role == Role.SUPER_ADMIN
    form = (SuperCollectionCreateForm if is_super else CollectionCreateForm)(request.POST or None)
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        unit = c["unit_coordinator"] if is_super else request.user
        try:
            _cols, _created = services.record_collection(
                unit,
                recipient_data=form.recipient_data(),
                collected_on=c["collected_on"],
                quantity=c["quantity"] or 1,
                coupon_numbers=c["coupon_numbers"],
                submission_key=c["submission_key"],
            )
        except ServiceError as exc:
            form.add_error(None, exc.message)
        else:
            return redirect("collection:done", key=c["submission_key"])
    return render(
        request,
        "collection/collection_form.html",
        {
            "form": form,
            "price": price,
            "remaining": None if is_super else services.remaining_for(request.user),
            "mode": "create",
            **({} if is_super else _picker_context(request.user)),
        },
    )


def _picker_context(unit_user):
    """Available coupons (grouped by book) a Unit Coordinator can pick from."""
    groups, book_total = tk_services.available_numbers_by_book(unit_user)
    return {"coupon_groups": groups, "coupon_books_more": book_total > len(groups)}


@role_required(Role.UNIT)
def recipient_add_ticket(request, pk):
    recipient = get_object_or_404(recipients_for(request.user), pk=pk)  # own recipients only
    price = _price_or_warn(request)
    form = AddTicketForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        try:
            services.record_collection(
                request.user,
                recipient=recipient,
                collected_on=c["collected_on"],
                quantity=c["quantity"] or 1,
                coupon_numbers=c["coupon_numbers"],
                submission_key=c["submission_key"],
            )
        except ServiceError as exc:
            form.add_error(None, exc.message)
        else:
            return redirect("collection:done", key=c["submission_key"])
    return render(
        request,
        "collection/collection_form.html",
        {
            "form": form, "price": price, "remaining": services.remaining_for(request.user), "mode": "add",
            "recipient": recipient, **_picker_context(request.user),
        },
    )


@role_required(Role.UNIT, Role.SUPER_ADMIN)
def collection_done(request, key):
    qs = Collection.objects.filter(submission_key=key)
    if request.user.role == Role.UNIT:
        qs = qs.filter(unit_coordinator_id=request.user.pk)
    collections = list(qs.select_related("ticket", "recipient", "unit_coordinator__panchayat").order_by("ticket_id"))
    if not collections:
        return redirect("collection:list")
    collections, other = _with_links(collections)
    unit = collections[0].unit_coordinator
    total_amount = sum((c.amount for c in collections), Decimal("0"))
    return render(
        request,
        "collection/collection_done.html",
        {
            "collections": collections,
            "recipient": collections[0].recipient,
            "other_language": other,
            "remaining": services.remaining_for(unit),
            "unit": unit,
            "total_amount": total_amount,
            "collected_on": collections[0].collected_on,
            "whatsapp_url": services.combined_whatsapp_link(collections),
            "whatsapp_url_other": services.combined_whatsapp_link(collections, other),
        },
    )


@role_required(*ALL_ROLES)
def collection_list(request):
    qs = collections_for(request.user).select_related(
        "ticket", "recipient", "unit_coordinator", "unit_coordinator__panchayat", "unit_coordinator__parent"
    )
    unit = _unit_filter(request)
    if unit:
        qs = qs.filter(unit_coordinator__unit_id=unit)
    return render(
        request,
        "collection/collection_list.html",
        {
            "collections": paginate(request, qs.order_by("-created_at", "-ticket_id")),
            "unit_filter": unit,
            "units": _filter_units(request),
        },
    )


@role_required(*ALL_ROLES)
def collection_detail(request, pk):
    collection = get_object_or_404(
        collections_for(request.user).select_related(
            "ticket", "recipient", "unit_coordinator__panchayat", "unit_coordinator__parent__parent", "ticket__admin"
        ),
        pk=pk,
    )
    (collection,), other = _with_links([collection])
    return render(
        request,
        "collection/collection_detail.html",
        {
            "c": collection,
            "other_language": other,
            "can_edit": request.user.role == Role.UNIT and collection.unit_coordinator_id == request.user.pk,
            "is_super": request.user.role == Role.SUPER_ADMIN,
            "can_manage": request.user.role == Role.SUPER_ADMIN
            or (request.user.role == Role.UNIT and collection.unit_coordinator_id == request.user.pk),
        },
    )


@role_required(Role.UNIT, Role.SUPER_ADMIN)
def collection_edit(request, pk):
    qs = Collection.objects.select_related("recipient", "ticket")
    if request.user.role == Role.UNIT:
        qs = qs.filter(unit_coordinator_id=request.user.pk)
    collection = get_object_or_404(qs, pk=pk)
    r = collection.recipient
    initial = {
        "name": r.name, "phone": r.phone, "whatsapp": r.whatsapp,
        "collected_on": collection.collected_on,
    }
    form = CollectionEditForm(request.POST or None, initial=initial)
    form.price = collection.amount
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        try:
            services.update_collection(
                request.user, collection.pk,
                recipient_data=form.recipient_data(),
                collected_on=c["collected_on"],
            )
        except ServiceError as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, _("Record updated."))
            return redirect("collection:detail", pk=collection.pk)
    return render(
        request, "collection/collection_form.html",
        {"form": form, "price": collection.amount, "mode": "edit", "collection": collection},
    )


@role_required(Role.SUPER_ADMIN)
def collection_delete(request, pk):
    """POST only: Super Admin removes a collection (its coupon becomes available again)."""
    fallback = "collection:list"
    if request.method != "POST":
        return redirect(fallback)
    collection = get_object_or_404(Collection, pk=pk)
    try:
        ticket_id = services.delete_collection(request.user, collection.pk)
    except ServiceError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(
            request, _("Collection for coupon %(t)s deleted. The coupon is available again.") % {"t": f"{ticket_id:05d}"}
        )
    return redirect(safe_next(request, fallback))


@role_required(Role.SUPER_ADMIN)
def recipient_edit(request, pk):
    recipient = get_object_or_404(Recipient, pk=pk)
    initial = {k: getattr(recipient, k) for k in ("name", "phone", "whatsapp")}
    form = RecipientEditForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        try:
            services.update_recipient(request.user, recipient.pk, form.recipient_data())
        except ServiceError as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, _("Recipient updated."))
            return redirect("collection:recipient_detail", pk=recipient.pk)
    return render(request, "collection/recipient_form.html", {"form": form, "recipient": recipient})


@role_required(Role.SUPER_ADMIN)
def recipient_delete(request, pk):
    """POST only: Super Admin deletes a recipient and all their collections (coupons are freed)."""
    if request.method != "POST":
        return redirect("collection:recipients")
    recipient = get_object_or_404(Recipient, pk=pk)
    name = recipient.name
    try:
        freed = services.delete_recipient(request.user, recipient.pk)
    except ServiceError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(
            request, _("Recipient “%(n)s” deleted. %(c)s coupon(s) are available again.") % {"n": name, "c": freed}
        )
    return redirect("collection:recipients")


def _unit_filter(request):
    """Unit id from ``?unit=`` (digits only) for the roles that see more than one unit."""
    value = request.GET.get("unit")
    if request.user.role != Role.UNIT and value and value.isdigit():
        return int(value)
    return None


def _filter_units(request):
    """Units offered in the filter dropdown (none for a Unit Coordinator, who only has their own)."""
    if request.user.role == Role.UNIT:
        return Unit.objects.none()
    return units_for(request.user).select_related("panchayat").order_by("panchayat__name", "name")


@role_required(*ALL_ROLES)
def recipient_list(request):
    qs = recipients_for(request.user).select_related("unit_coordinator", "unit_coordinator__panchayat")
    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(phone__icontains=q) | Q(whatsapp__icontains=q))
    unit = _unit_filter(request)
    if unit:
        qs = qs.filter(unit_coordinator__unit_id=unit)
    # ~30k recipients: count only the page being shown instead of annotating the whole table.
    page = paginate(request, qs.order_by("-created_at", "-id"))
    counts = dict(
        Collection.objects.filter(recipient_id__in=[r.pk for r in page]).values_list("recipient_id").annotate(n=Count("pk"))
    )
    for r in page:
        r.ticket_count = counts.get(r.pk, 0)
    return render(
        request,
        "collection/recipient_list.html",
        {"recipients": page, "q": q, "unit_filter": unit, "units": _filter_units(request)},
    )


@role_required(*ALL_ROLES)
def recipient_detail(request, pk):
    recipient = get_object_or_404(
        recipients_for(request.user).select_related("unit_coordinator__panchayat"), pk=pk
    )
    collections = list(
        recipient.collections.select_related("ticket", "recipient", "unit_coordinator__panchayat").order_by("ticket_id")
    )
    other = "ml" if (get_language() or "en").startswith("en") else "en"
    can_add = request.user.role == Role.UNIT and recipient.unit_coordinator_id == request.user.pk
    can_share = request.user.role == Role.SUPER_ADMIN or can_add
    total_amount = sum((c.amount for c in collections), Decimal("0"))
    return render(
        request,
        "collection/recipient_detail.html",
        {
            "recipient": recipient,
            "collections": collections,
            "total_amount": total_amount,
            "can_add": can_add,
            "can_share": can_share,
            "is_super": request.user.role == Role.SUPER_ADMIN,
            "other_language": other,
            "whatsapp_url": services.combined_whatsapp_link(collections) if collections else "",
            "whatsapp_url_other": services.combined_whatsapp_link(collections, other) if collections else "",
        },
    )

# ------------------------------------------------------------ money submission
@role_required(*ALL_ROLES)
def submission_list(request):
    """Unit Coordinators see their own requests, Admins the ones addressed to them (and may decide them);
    every other level sees the submitted / pending position of its scope, read-only."""
    qs = submissions_for(request.user).select_related("unit_coordinator__panchayat", "admin", "decided_by")
    if request.user.role == Role.ADMIN and request.GET.get("scope") != "all":
        qs = qs.filter(admin_id=request.user.pk)
    status = request.GET.get("status")
    if status in SubmissionStatus.values:
        qs = qs.filter(status=status)
    context = {
        "submissions": paginate(request, qs),
        "status": status,
        "statuses": SubmissionStatus.choices,
        "can_decide": request.user.role == Role.ADMIN,
        "scope_all": request.GET.get("scope") == "all",
    }
    if request.user.role == Role.UNIT:
        context["money"] = services.money_summary(request.user)
        context["site_settings"] = SiteSettings.load()
    return render(request, "collection/submission_list.html", context)


@role_required(Role.UNIT)
def submission_create(request):
    money = services.money_summary(request.user)
    form = MoneySubmissionForm(request.POST or None, request.FILES or None)
    site_settings = SiteSettings.load()
    parent = request.user.parent
    admin = parent.parent if parent and parent.parent and parent.parent.role == Role.ADMIN else None
    if request.method == "POST" and form.is_valid():
        c = form.cleaned_data
        try:
            _sub, created = services.request_submission(
                request.user,
                amount=c["amount"],
                note=c["note"],
                submission_key=c["submission_key"],
                payment_screenshot=c.get("payment_screenshot"),
            )
        except ServiceError as exc:
            form.add_error(None, exc.message)
        else:
            if created:
                messages.success(request, _("Request sent. It is pending approval by your Admin."))
            return redirect("collection:submissions")
    return render(
        request,
        "collection/submission_form.html",
        {
            "form": form,
            "money": money,
            "site_settings": site_settings,
            "admin": admin,
        },
    )


@role_required(Role.ADMIN)
def submission_decide(request, pk, decision):
    """POST only: the addressed Admin approves or rejects a request."""
    if request.method != "POST":
        return redirect("collection:submissions")
    submission = get_object_or_404(MoneySubmission, pk=pk)
    try:
        services.decide_submission(request.user, submission.pk, approve=decision == "approve")
    except ServiceError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(
            request,
            (_("Approved ₹%(a)s from %(u)s.") if decision == "approve" else _("Rejected the request of ₹%(a)s from %(u)s."))
            % {"a": submission.amount, "u": submission.unit_coordinator.full_name},
        )
    return redirect(safe_next(request, "collection:submissions"))
