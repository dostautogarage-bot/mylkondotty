from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from accounts.models import Role

from .forms import TicketPriceForm
from .models import SiteSettings
from .permissions import role_required


@role_required(Role.SUPER_ADMIN)
def settings_view(request):
    """Super Admin configures the single fixed ticket price (applies to new entries only)."""
    site = SiteSettings.load()
    form = TicketPriceForm(request.POST or None, instance=site)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Coupon price saved."))
        return redirect("core:settings")
    return render(request, "core/settings.html", {"form": form, "site": site})


# ------------------------------------------------------------------ PWA
def manifest(request):
    return render(request, "pwa/manifest.webmanifest", content_type="application/manifest+json")


def service_worker(request):
    """Served from the site root so the worker's scope covers the whole app."""
    response = render(request, "pwa/service-worker.js", content_type="application/javascript")
    response["Service-Worker-Allowed"] = "/"
    response["Cache-Control"] = "no-cache"
    return response


def offline(request):
    return render(request, "pwa/offline.html")


def permission_denied(request, exception=None):
    return render(request, "errors/403.html", status=403)


def not_found(request, exception=None):
    return render(request, "errors/404.html", status=404)
