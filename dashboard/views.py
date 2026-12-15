from django.contrib.auth.decorators import login_required
from django.shortcuts import render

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
    ctx = services.build_dashboard(request.user)
    for key, param in PAGED_TABLES.items():
        if key in ctx:
            ctx[key] = paginate(request, ctx[key], per_page=DASHBOARD_PAGE_SIZE, param=param)
    if request.user.role == "unit":
        ctx["recent_recipients"] = (
            recipients_for(request.user).order_by("-created_at", "-id")[:10]
        )
    return render(request, TEMPLATES[request.user.role], ctx)
