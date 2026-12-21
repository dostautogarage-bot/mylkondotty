from pathlib import Path

from django.conf import settings
from django.utils.translation import gettext as _

from .models import SiteSettings


def _asset_version():
    """Changes whenever our own CSS/JS changes, so browsers never keep a stale copy."""
    mtimes = []
    for name in ("css/app.css", "js/app.js", "js/pwa.js"):
        for base in settings.STATICFILES_DIRS:
            path = Path(base) / name
            if path.exists():
                mtimes.append(int(path.stat().st_mtime))
    return str(max(mtimes)) if mtimes else "1"


def site(request):
    return {
        "SITE_TITLE": _("MYL Connect - Kondotty"),
        "SITE_SUBTITLE": _("Kondotty Constituency MYL Activity & Fund Manager"),
        "TOTAL_TICKETS": SiteSettings.current_total(),
        "ASSET_VERSION": _asset_version(),
    }
