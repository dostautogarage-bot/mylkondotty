from django.conf import settings
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from accounts.models import Role

from .forms import HeroPosterForm, TicketPriceForm
from .models import HeroPoster, SiteSettings
from .permissions import role_required


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
def settings_view(request):
    """Super Admin and Admins configure ticket price, payment QR code, WhatsApp templates, and hero posters."""
    site = SiteSettings.load()
    form = TicketPriceForm(request.POST or None, request.FILES or None, instance=site)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Settings saved."))
        return redirect("core:settings")
    poster_form = HeroPosterForm()
    posters = HeroPoster.objects.all()
    return render(
        request,
        "core/settings.html",
        {"form": form, "site": site, "poster_form": poster_form, "posters": posters},
    )


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
@require_POST
def hero_poster_create(request):
    """Upload a new poster image for the dashboard hero carousel."""
    form = HeroPosterForm(request.POST, request.FILES)
    if form.is_valid():
        poster = form.save(commit=False)
        poster.uploaded_by = request.user
        poster.save()
        messages.success(request, _("Carousel poster added."))
    else:
        for err in form.errors.values():
            for msg in err:
                messages.error(request, msg)
    return redirect(f"{redirect('core:settings').url}#hero-posters")


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
@require_POST
def hero_poster_toggle(request, pk):
    """Show or hide a poster in the dashboard hero carousel."""
    poster = get_object_or_404(HeroPoster, pk=pk)
    poster.is_active = not poster.is_active
    poster.save(update_fields=["is_active"])
    state = _("visible") if poster.is_active else _("hidden")
    messages.success(request, _("Poster is now %(state)s.") % {"state": state})
    return redirect(f"{redirect('core:settings').url}#hero-posters")


@role_required(Role.SUPER_ADMIN, Role.ADMIN)
@require_POST
def hero_poster_delete(request, pk):
    """Delete a poster from the dashboard hero carousel."""
    poster = get_object_or_404(HeroPoster, pk=pk)
    if poster.image:
        poster.image.delete(save=False)
    poster.delete()
    messages.success(request, _("Carousel poster deleted."))
    return redirect(f"{redirect('core:settings').url}#hero-posters")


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
