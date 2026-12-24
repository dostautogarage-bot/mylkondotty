from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _

from accounts.models import Role, User
from core.exceptions import ServiceError
from core.pagination import paginate
from core.permissions import role_required
from core.scope import manageable_users, panchayats_for, tickets_for
from core.utils import format_books, safe_next

from . import services, status_services
from .forms import BookAssignForm, TotalCouponsForm
from .models import BOOK_SIZE, TicketStatus


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def allocation_overview(request):
    """Lists direct subordinates and the books they hold; the assignment form lives on the next page."""
    summary = services.allocation_summary(request.user)
    return render(
        request,
        "tickets/allocation_overview.html",
        {"rows": paginate(request, services.subordinate_rows(request.user)), "summary": summary},
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def allocate(request, pk):
    target = get_object_or_404(manageable_users(request.user), pk=pk)  # direct children only
    form = BookAssignForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            books, count = services.assign_books(request.user, target.pk, form.cleaned_data["books"])
        except ServiceError as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(
                request,
                _("Assigned %(count)s coupons (books %(books)s) to %(user)s.")
                % {"count": count, "books": format_books(books), "user": target},
            )
            return redirect("tickets:allocations")
    summary = services.allocation_summary(request.user)
    held = services.books_text_for([target]).get(target.pk, "")
    return render(
        request,
        "tickets/allocate.html",
        {"form": form, "target": target, "summary": summary, "held_books": held, "book_size": BOOK_SIZE},
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def allocate_pending(request, pk):
    """POST only: give ``pk`` every coupon book the user still has unassigned (earlier assignments stay as they are)."""
    if request.method != "POST":
        return redirect("tickets:allocations")
    target = get_object_or_404(manageable_users(request.user), pk=pk)  # direct children only
    try:
        books, count = services.assign_books(request.user, target.pk, None)
    except ServiceError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(
            request,
            _("Assigned all pending coupons: %(count)s coupons (books %(books)s) to %(user)s.")
            % {"count": count, "books": format_books(books), "user": target},
        )
    return redirect(safe_next(request, "tickets:allocations"))


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def release(request, pk):
    """POST only: a parent (or the Super Admin) takes a user's books back so they can be reassigned."""
    fallback = "tickets:allocations"
    if request.method != "POST":
        return redirect(fallback)
    scope = User.objects.exclude(role=Role.SUPER_ADMIN) if request.user.role == Role.SUPER_ADMIN else manageable_users(request.user)
    target = get_object_or_404(scope, pk=pk)
    try:
        _target, books, count = services.release_books(request.user, target.pk)
    except ServiceError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(
            request,
            _("Released books %(books)s (%(count)s coupons) from %(user)s. You can assign them again.")
            % {"books": format_books(books), "count": count, "user": target.full_name},
        )
    return redirect(safe_next(request, fallback))


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def configure(request):
    """Super Admin / Admin set the total number of coupons (books are generated automatically)."""
    total = services.total_tickets()
    form = TotalCouponsForm(request.POST or None, initial={"total_coupons": total})
    if request.method == "POST" and form.is_valid():
        try:
            created, removed = services.set_total_coupons(request.user, form.cleaned_data["total_coupons"])
        except ServiceError as exc:
            form.add_error(None, exc.message)
        else:
            new_total = form.cleaned_data["total_coupons"]
            messages.success(
                request,
                _("Total coupons set to %(total)s (%(books)s books). %(created)s coupons generated, %(removed)s removed.")
                % {"total": new_total, "books": new_total // BOOK_SIZE, "created": created, "removed": removed},
            )
            return redirect("tickets:configure")
    return render(
        request,
        "tickets/configure.html",
        {"form": form, "total": total, "books": total // BOOK_SIZE, "book_size": BOOK_SIZE},
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT, Role.UNIT)
def books_overview(request):
    """Per-book availability and who holds each book (scoped to the viewer)."""
    page = paginate(request, services.book_rows(request.user), per_page=50)
    page.object_list = services.resolve_book_holders(page.object_list)
    return render(request, "tickets/books.html", {"books": page})


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT, Role.UNIT)
def my_tickets(request):
    """Exact coupon numbers: the viewer's coupons with issued / available status, filtered list."""
    user = request.user
    status = request.GET.get("status")
    qs = tickets_for(user).select_related("collection__recipient", "unit_coordinator", "panchayat_coordinator", "admin")
    if status in TicketStatus.values:
        qs = qs.filter(status=status)
    book = request.GET.get("book")
    book = int(book) if book and book.isdigit() else None
    if book:
        qs = qs.filter(book=book)
    own_books = "" if user.role == Role.SUPER_ADMIN else services.books_text_for([user]).get(user.pk, "")
    return render(
        request,
        "tickets/ticket_list.html",
        {
            "tickets": paginate(request, qs.order_by("number"), per_page=50),
            "status": status,
            "book": book,
            "own_books": own_books,
        },
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def ticket_status(request, panchayat_id=None):
    """Live coupon/ticket status across Panchayats, Area Coordinators, and Unit Coordinators."""
    user = request.user
    visible_panchayats = panchayats_for(user).order_by("name")
    q = (request.GET.get("q") or "").strip()

    raw_panchayat = request.GET.get("panchayat")
    selected_id = panchayat_id
    if selected_id is None and raw_panchayat and raw_panchayat.isdigit():
        selected_id = int(raw_panchayat)
    if selected_id is None and user.role == Role.PANCHAYAT:
        selected_id = user.panchayat_id

    if selected_id is not None:
        selected_panchayat = get_object_or_404(visible_panchayats, pk=selected_id)
        raw_unit = request.GET.get("unit")
        unit_id = int(raw_unit) if raw_unit and raw_unit.isdigit() else None
        detail = status_services.panchayat_status_detail(user, selected_panchayat, unit_id=unit_id, q=q)
        return render(
            request,
            "tickets/ticket_status.html",
            {
                "panchayats": visible_panchayats,
                "selected_panchayat": selected_panchayat,
                "q": q,
                "unit_id": unit_id,
                "summary": detail["summary"],
                "wards": detail["wards"],
                "area_coordinators": detail["area_coordinators"],
                "unit_coordinators": paginate(request, detail["unit_coordinators"], per_page=25, param="uc_page"),
            },
        )

    panchayat_rows = paginate(request, status_services.panchayat_status_rows(user, q=q), per_page=25)
    return render(
        request,
        "tickets/ticket_status.html",
        {
            "panchayats": visible_panchayats,
            "selected_panchayat": None,
            "q": q,
            "panchayat_rows": panchayat_rows,
        },
    )
