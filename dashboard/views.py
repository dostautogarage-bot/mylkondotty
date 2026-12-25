from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from core.models import HeroPoster
from core.pagination import paginate
from core.scope import recipients_for

from . import services

TEMPLATES = {
    "super_admin": "dashboard/super_admin.html",
    "admin": "dashboard/admin.html",
    "panchayat": "dashboard/panchayat.html",
    "unit": "dashboard/unit.html",
}

# Performance tables on the dashboards: context key -> its own page parameter, so paging one
# table does not reset the others. (Top 5 and alerts are computed from the full lists first.)
PAGED_TABLES = {
    "admin_rows": "admin_page",
    "panchayat_rows": "panchayat_page",
    "pc_rows": "pc_page",
    "unit_rows": "unit_page",
}
DASHBOARD_PAGE_SIZE = 10


@login_required
def home(request):
    """Common landing URL: dispatches on the authenticated user's role."""
    user = request.user
    is_admin_readonly = bool(user.role == "panchayat" and user.has_admin_readonly and request.GET.get("view") == "admin")
    ctx = services.build_dashboard(user, as_admin=is_admin_readonly)
    for key, param in PAGED_TABLES.items():
        if key in ctx:
            ctx[key] = paginate(request, ctx[key], per_page=DASHBOARD_PAGE_SIZE, param=param)
    if user.role == "unit":
        ctx["recent_recipients"] = (
            recipients_for(request.user).order_by("-created_at", "-id")[:10]
        )
    ctx["is_admin_readonly"] = is_admin_readonly
    ctx["hero_posters"] = list(HeroPoster.objects.filter(is_active=True).order_by("display_order", "id"))
    template_role = "admin" if is_admin_readonly else user.role
    return render(request, TEMPLATES[template_role], ctx)


@login_required
def clubs(request):
    """Unit Coordinator Clubs page (Silver 10k+ to Diamond 30k+), visible to all users."""
    return render(request, "dashboard/clubs.html", {"clubs": services.unit_clubs(request.user)})
