from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth import views as auth_views
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from core.exceptions import ServiceError
from core.pagination import paginate
from core.permissions import role_required
from core.scope import editable_users, manageable_users, panchayats_for, units_for, users_for
from core.utils import safe_next
from tickets.services import books_text_for

from . import services
from .forms import (
    AccountEditForm,
    LoginForm,
    PanchayatAccountEditForm,
    PanchayatCoordinatorCreateForm,
    PanchayatForm,
    PasswordResetForm,
    SuperPanchayatCoordinatorCreateForm,
    SuperUnitCreateForm,
    SuperUnitForm,
    UnitAccountEditForm,
    UnitForm,
    UnitCoordinatorCreateForm,
    AccountCreateForm,
    UserPhotoForm,
)
from .models import CHILD_ROLE, Panchayat, Role, Unit, User


class LoginView(auth_views.LoginView):
    authentication_form = LoginForm
    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def get_success_url(self):
        # Role -> dashboard; the dashboard view dispatches on the authenticated user's role.
        return self.get_redirect_url() or "/"


def logout_view(request):
    """Manual logout only (POST)."""
    if request.method == "POST":
        logout(request)
        return redirect("accounts:login")
    return redirect("dashboard:home")


def _attach_books(page):
    """Give every user on ``page`` a ``books`` attribute: the coupon books they hold (compact text)."""
    users = list(page)
    held = books_text_for(users)
    for u in users:
        u.books = held.get(u.pk, "")


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def account_list(request):
    """Subordinate accounts of the user's level. Admins see every Admin's subordinates (shared, read-only for
    the ones they did not create); an Area Coordinator also sees same-panchayat peers read-only."""
    user = request.user
    child_role = CHILD_ROLE[user.role]
    if user.role == Role.ADMIN:
        children = users_for(user, child_role)
    else:
        children = manageable_users(user)
    children = children.select_related("panchayat", "parent").order_by("full_name")
    q = (request.GET.get("q") or "").strip()
    if q:
        children = children.filter(
            Q(full_name__icontains=q) | Q(username__icontains=q) | Q(unit_name__icontains=q)
            | Q(panchayat__name__icontains=q) | Q(phone__icontains=q)
        )
    peers = None
    if user.role == Role.PANCHAYAT:
        peers = paginate(
            request,
            users_for(user, Role.PANCHAYAT).exclude(pk=user.pk).select_related("panchayat").order_by("full_name"),
            per_page=10,
            param="peer_page",
        )
    page = paginate(request, children)
    _attach_books(page)
    return render(
        request,
        "accounts/account_list.html",
        {
            "children": page,
            "child_role": child_role,
            "child_role_label": Role(child_role).label,
            "peers": peers,
            "q": q,
        },
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def account_create(request):
    user = request.user
    child_role = CHILD_ROLE[user.role]
    on_behalf_field = None
    if user.role == Role.SUPER_ADMIN:
        # Super Admin may also create a Panchayat / Unit Coordinator on behalf of an existing parent.
        requested = request.GET.get("role") or request.POST.get("role")
        if requested == Role.PANCHAYAT:
            child_role, on_behalf_field = Role.PANCHAYAT, "admin"
            form_class, form_kwargs = SuperPanchayatCoordinatorCreateForm, {}
        elif requested == Role.UNIT:
            child_role, on_behalf_field = Role.UNIT, "parent"
            form_class, form_kwargs = SuperUnitCreateForm, {}
        else:
            form_class, form_kwargs = AccountCreateForm, {}
    elif child_role == Role.PANCHAYAT:
        form_class, form_kwargs = PanchayatCoordinatorCreateForm, {}
    elif child_role == Role.UNIT:
        form_class, form_kwargs = UnitCoordinatorCreateForm, {"panchayat": user.panchayat}
    else:
        form_class, form_kwargs = AccountCreateForm, {}

    form = form_class(request.POST or None, **form_kwargs)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            created = services.create_subordinate(
                user,
                username=data["username"],
                password=data["password"],
                full_name=data["full_name"],
                designation=data.get("designation", ""),
                phone=data.get("phone", ""),
                address=data.get("address", ""),
                panchayat=data.get("panchayat"),
                new_panchayat_name=data.get("new_panchayat_name"),
                new_panchayat_kind=data.get("new_panchayat_kind"),
                unit=data.get("unit"),
                new_unit_name=data.get("new_unit_name", ""),
                has_admin_readonly=data.get("has_admin_readonly", False),
                on_behalf_of=data.get(on_behalf_field) if on_behalf_field else None,
            )
        except ServiceError as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, _("Account “%(u)s” created.") % {"u": created.username})
            return redirect("accounts:directory" if on_behalf_field else "accounts:list")
    return render(
        request,
        "accounts/account_form.html",
        {
            "form": form,
            "child_role": child_role,
            "child_role_label": Role(child_role).label,
            "on_behalf": bool(on_behalf_field),
        },
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def account_reset_password(request, pk):
    # Scoped lookup: the immediate parent (or the Super Admin) only (IDOR-safe).
    target = get_object_or_404(editable_users(request.user), pk=pk)
    form = PasswordResetForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.reset_password(request.user, target.pk, form.cleaned_data["new_password"])
        except ServiceError as exc:
            form.add_error("new_password", exc.message)
        else:
            messages.success(request, _("Password for “%(u)s” has been reset.") % {"u": target.username})
            return redirect(safe_next(request, _home_for(request.user)))
    return render(request, "accounts/password_reset.html", {"form": form, "target": target})


def _home_for(user):
    """Where account actions return to: the Super Admin's all-users directory, others' own list."""
    return "accounts:directory" if user.role == Role.SUPER_ADMIN else "accounts:list"


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def account_edit(request, pk):
    # Scoped lookup: the immediate parent (or the Super Admin) only (IDOR-safe).
    target = get_object_or_404(editable_users(request.user), pk=pk)
    is_unit = target.role == Role.UNIT
    initial = {
        "full_name": target.full_name, "username": target.username, "unit": target.unit_id,
        "designation": target.designation, "phone": target.phone, "address": target.address,
        "has_admin_readonly": target.has_admin_readonly,
    }
    if is_unit:
        form = UnitAccountEditForm(request.POST or None, initial=initial, panchayat=target.panchayat)
    elif target.role == Role.PANCHAYAT:
        form = PanchayatAccountEditForm(request.POST or None, initial=initial)
    else:
        form = AccountEditForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            services.update_account(
                request.user,
                target.pk,
                full_name=data["full_name"],
                username=data["username"],
                designation=data.get("designation", ""),
                phone=data.get("phone", ""),
                address=data.get("address", ""),
                unit=data.get("unit"),
                new_unit_name=data.get("new_unit_name", ""),
                has_admin_readonly=data.get("has_admin_readonly"),
            )
        except ServiceError as exc:
            form.add_error(None, exc.message)
        else:
            messages.success(request, _("Account “%(u)s” updated.") % {"u": data["username"]})
            return redirect(safe_next(request, _home_for(request.user)))
    return render(request, "accounts/account_edit.html", {"form": form, "target": target})


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def account_toggle_admin_readonly(request, pk):
    """POST only: Admin / Super Admin toggles read-only Admin overview for a Area Coordinator."""
    if request.method != "POST":
        return redirect(_home_for(request.user))
    target = get_object_or_404(User.objects.filter(role=Role.PANCHAYAT), pk=pk)
    if request.user.role != Role.SUPER_ADMIN and target.parent_id != request.user.pk:
        messages.error(request, _("You are not allowed to change permissions for this account."))
        return redirect(_home_for(request.user))
    target.has_admin_readonly = not target.has_admin_readonly
    target.save(update_fields=["has_admin_readonly"])
    status_label = _("granted") if target.has_admin_readonly else _("revoked")
    messages.success(
        request,
        _("Admin Overview (Read-only) %(status)s for “%(u)s”.") % {"status": status_label, "u": target.full_name},
    )
    return redirect(safe_next(request, _home_for(request.user)))


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def account_delete(request, pk):
    """POST only. Refused (with a message) while tickets are allocated to the account."""
    if request.method != "POST":
        return redirect(_home_for(request.user))
    target = get_object_or_404(editable_users(request.user), pk=pk)
    name = target.full_name
    try:
        services.delete_account(request.user, target.pk)
    except ServiceError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, _("Account “%(u)s” deleted.") % {"u": name})
    return redirect(safe_next(request, _home_for(request.user)))


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def account_detail_list(request):
    """Read-only directory of every account the user may view (all levels below)."""
    role = request.GET.get("role")
    qs = users_for(request.user).exclude(pk=request.user.pk).select_related("panchayat", "parent")
    if role in Role.values:
        qs = qs.filter(role=role)
    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(
            Q(full_name__icontains=q) | Q(username__icontains=q) | Q(unit_name__icontains=q)
            | Q(panchayat__name__icontains=q) | Q(phone__icontains=q)
        )
    page = paginate(request, qs.order_by("role", "full_name"))
    _attach_books(page)
    return render(
        request,
        "accounts/directory.html",
        {"users": page, "role_filter": role, "roles": Role, "q": q},
    )


# ---------------------------------------------------------------- Panchayats
@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)
def panchayat_list(request):
    qs = panchayats_for(request.user).order_by("name")
    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(name__icontains=q)
    return render(
        request,
        "accounts/panchayat_list.html",
        {
            "q": q,
            "panchayats": paginate(request, qs),
            "can_manage": request.user.role in (Role.ADMIN, Role.SUPER_ADMIN),
            "can_delete": request.user.role == Role.SUPER_ADMIN,
        },
    )


@role_required(Role.ADMIN, Role.SUPER_ADMIN)
def panchayat_create(request):
    form = PanchayatForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            services.create_panchayat(request.user, form.cleaned_data["name"], form.cleaned_data["kind"])
        except ServiceError as exc:
            form.add_error("name", exc.message)
        else:
            messages.success(request, _("Panchayat created."))
            return redirect("accounts:panchayats")
    return render(request, "accounts/panchayat_form.html", {"form": form, "editing": False})


@role_required(Role.SUPER_ADMIN)
def panchayat_delete(request, pk):
    """POST only. Refused while coordinators or tickets still belong to the panchayat."""
    if request.method != "POST":
        return redirect("accounts:panchayats")
    panchayat = get_object_or_404(Panchayat, pk=pk)
    name = panchayat.name
    try:
        services.delete_panchayat(request.user, panchayat.pk)
    except ServiceError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, _("Panchayat “%(p)s” deleted.") % {"p": name})
    return redirect("accounts:panchayats")


@role_required(Role.ADMIN, Role.SUPER_ADMIN)
def panchayat_edit(request, pk):
    panchayat = get_object_or_404(Panchayat, pk=pk)
    form = PanchayatForm(request.POST or None, initial={"name": panchayat.name, "kind": panchayat.kind})
    if request.method == "POST" and form.is_valid():
        try:
            services.rename_panchayat(request.user, panchayat, form.cleaned_data["name"], form.cleaned_data["kind"])
        except ServiceError as exc:
            form.add_error("name", exc.message)
        else:
            messages.success(request, _("Panchayat updated."))
            return redirect("accounts:panchayats")
    return render(request, "accounts/panchayat_form.html", {"form": form, "editing": True, "panchayat": panchayat})


# ---------------------------------------------------------------- Units
UNIT_MANAGERS = (Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)


@role_required(*UNIT_MANAGERS)
def unit_list(request):
    qs = units_for(request.user).select_related("panchayat").annotate(
        coordinator_count=Count("coordinators")
    )
    q = (request.GET.get("q") or "").strip()
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(panchayat__name__icontains=q))
    panchayat = request.GET.get("panchayat")
    if panchayat and panchayat.isdigit():
        qs = qs.filter(panchayat_id=int(panchayat))
    return render(
        request,
        "accounts/unit_list.html",
        {
            "units": paginate(request, qs.order_by("panchayat__name", "name")),
            "q": q,
            "panchayat_filter": panchayat or "",
            "panchayats": panchayats_for(request.user).order_by("name"),
            "can_delete": True,
        },
    )


def _unit_form(request, data=None):
    """Super Admin / Admin choose the panchayat; a Area Coordinator always uses their own."""
    if request.user.role == Role.PANCHAYAT:
        return UnitForm(data)
    return SuperUnitForm(data, panchayats=panchayats_for(request.user))


@role_required(*UNIT_MANAGERS)
def unit_create(request):
    form = _unit_form(request, request.POST or None)
    if request.method == "POST" and form.is_valid():
        if request.user.role == Role.PANCHAYAT:
            panchayat = request.user.panchayat
        else:
            panchayat = form.cleaned_data["panchayat"]
        try:
            services.create_unit(request.user, panchayat, form.cleaned_data["name"])
        except ServiceError as exc:
            form.add_error("name", exc.message)
        else:
            messages.success(request, _("Unit created."))
            return redirect("accounts:units")
    return render(request, "accounts/unit_form.html", {"form": form, "editing": False})


@role_required(*UNIT_MANAGERS)
def unit_edit(request, pk):
    unit = get_object_or_404(units_for(request.user), pk=pk)
    form = UnitForm(request.POST or None, initial={"name": unit.name})
    if request.method == "POST" and form.is_valid():
        try:
            services.rename_unit(request.user, unit.pk, form.cleaned_data["name"])
        except ServiceError as exc:
            form.add_error("name", exc.message)
        else:
            messages.success(request, _("Unit updated."))
            return redirect("accounts:units")
    return render(request, "accounts/unit_form.html", {"form": form, "editing": True, "unit": unit})


@role_required(*UNIT_MANAGERS)
def unit_delete(request, pk):
    """POST only. Refused while a Unit Coordinator is still assigned to the unit."""
    if request.method != "POST":
        return redirect("accounts:units")
    unit = get_object_or_404(units_for(request.user), pk=pk)
    name = unit.name
    try:
        services.delete_unit(request.user, unit.pk)
    except ServiceError as exc:
        messages.error(request, exc.message)
    else:
        messages.success(request, _("Unit “%(u)s” deleted.") % {"u": name})
    return redirect("accounts:units")


@login_required
def upload_photo(request):
    """Allows any logged-in user to upload, update, or remove their profile photo from their home page."""
    fallback = "dashboard:home"
    if request.method == "POST":
        if "remove_photo" in request.POST:
            if request.user.photo:
                request.user.photo.delete(save=False)
                request.user.photo = None
                request.user.save(update_fields=["photo"])
            messages.success(request, _("Photo removed."))
            return redirect(safe_next(request, fallback))

        form = UserPhotoForm(request.POST, request.FILES, instance=request.user)
        if form.is_valid():
            form.save()
            messages.success(request, _("Photo updated successfully."))
        else:
            for error_list in form.errors.values():
                for error in error_list:
                    messages.error(request, error)
    return redirect(safe_next(request, fallback))
