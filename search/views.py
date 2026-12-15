from django.shortcuts import render

from accounts.models import Role
from core.pagination import paginate
from core.permissions import role_required

from . import services


@role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT, Role.UNIT)
def search_view(request):
    term = (request.GET.get("q") or "").strip()
    ticket, collections = services.search_tickets(request.user, term)
    searched = bool(term)
    ticket_not_found = searched and services.parse_ticket_number(term) is not None and ticket is None
    return render(
        request,
        "search/results.html",
        {
            "q": term,
            "searched": searched,
            "ticket": ticket,
            "ticket_not_found": ticket_not_found and not collections.exists(),
            "results": paginate(request, collections),
        },
    )
