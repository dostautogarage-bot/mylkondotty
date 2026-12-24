from django.conf import settings
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _

from accounts.models import Role

from .forms import TicketPriceForm
from .models import SiteSettings
from .permissions import role_required


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def settings_view(request):
    """Super Admin and Admins configure ticket price, payment QR code, and WhatsApp receipt templates."""
    site = SiteSettings.load()
    form = TicketPriceForm(request.POST or None, request.FILES or None, instance=site)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Settings saved."))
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


def assetlinks(request):
    """Digital Asset Links for Android TWA / APK fullscreen verification."""
    payload = [
        {
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {
                "namespace": "android_app",
                "package_name": settings.ANDROID_PACKAGE_NAME,
                "sha256_cert_fingerprints": settings.ANDROID_SHA256_FINGERPRINTS,
            },
        }
    ]
    return JsonResponse(payload, safe=False)


def permission_denied(request, exception=None):
    return render(request, "errors/403.html", status=403)


def csrf_failure(request, reason=""):
    """Friendly 403 page when a stale CSRF token is submitted (e.g. cached tab / Back button)."""
    return render(request, "errors/csrf_403.html", {"reason": reason}, status=403)


def not_found(request, exception=None):
    return render(request, "errors/404.html", status=404)
