from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from accounts.models import Role
from core.permissions import role_required

from . import services

REPORT_ROLES = (Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)  # Unit Coordinators are excluded


@role_required(*REPORT_ROLES)
def report_index(request):
    as_admin = bool(request.user.role == Role.PANCHAYAT and request.user.has_admin_readonly and request.GET.get("scope") == "admin")
    return render(
        request,
        "reports/index.html",
        {
            "scope": services.scope_label(request.user, as_admin=as_admin),
            "as_admin": as_admin,
            "can_switch_scope": bool(request.user.role == Role.PANCHAYAT and request.user.has_admin_readonly),
        },
    )


def _filename(request, ext):
    return f"operational-fund-report-{timezone.localdate():%Y%m%d}.{ext}"


@role_required(*REPORT_ROLES)
def download_excel(request):
    as_admin = bool(request.user.role == Role.PANCHAYAT and request.user.has_admin_readonly and request.GET.get("scope") == "admin")
    sections = services.build_report(request.user, as_admin=as_admin)
    response = HttpResponse(
        services.render_excel(request.user, sections, as_admin=as_admin),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{_filename(request, "xlsx")}"'
    return response


@role_required(*REPORT_ROLES)
def download_pdf(request):
    as_admin = bool(request.user.role == Role.PANCHAYAT and request.user.has_admin_readonly and request.GET.get("scope") == "admin")
    sections = services.build_report(request.user, as_admin=as_admin)
    response = HttpResponse(services.render_pdf(request.user, sections, as_admin=as_admin), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{_filename(request, "pdf")}"'
    return response
