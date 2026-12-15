from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from accounts.models import Role
from core.permissions import role_required

from . import services

REPORT_ROLES = (Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)  # Unit Coordinators are excluded


@role_required(*REPORT_ROLES)
def report_index(request):
    return render(request, "reports/index.html", {"scope": services.scope_label(request.user)})


def _filename(request, ext):
    return f"operational-fund-report-{timezone.localdate():%Y%m%d}.{ext}"


@role_required(*REPORT_ROLES)
def download_excel(request):
    sections = services.build_report(request.user)
    response = HttpResponse(
        services.render_excel(request.user, sections),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{_filename(request, "xlsx")}"'
    return response


@role_required(*REPORT_ROLES)
def download_pdf(request):
    sections = services.build_report(request.user)
    response = HttpResponse(services.render_pdf(request.user, sections), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{_filename(request, "pdf")}"'
    return response
