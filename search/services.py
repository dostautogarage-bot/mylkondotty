"""Scoped search. Results are always limited to what the user may see."""
from django.db.models import Q

from accounts.models import Role
from core.scope import collections_for, tickets_for

from tickets.models import Ticket


def parse_ticket_number(term):
    term = (term or "").strip()
    if term.isdigit() and 0 < len(term) <= 5:
        number = int(term)
        if 1 <= number <= 30000:
            return number
    return None


def search_tickets(user, term):
    """Returns (ticket_match, collection_matches).

    ``ticket_match`` is the scoped ticket for an exact ticket-number search (with its full path),
    ``collection_matches`` are scoped collections matching name / phone / WhatsApp / house number.
    """
    term = (term or "").strip()
    ticket = None
    number = parse_ticket_number(term)
    if number is not None:
        ticket = (
            tickets_for(user)
            .select_related(
                "admin", "panchayat", "panchayat_coordinator", "unit_coordinator", "collection", "collection__recipient"
            )
            .filter(number=number)
            .first()
        )
    collections = collections_for(user).select_related(
        "ticket", "recipient", "unit_coordinator", "unit_coordinator__panchayat"
    )
    if term:
        q = (
            Q(recipient__name__icontains=term)
            | Q(recipient__phone__icontains=term)
            | Q(recipient__whatsapp__icontains=term)
        )
        digits = "".join(ch for ch in term if ch.isdigit())
        if digits and digits != term:
            q |= Q(recipient__phone__icontains=digits) | Q(recipient__whatsapp__icontains=digits)
        if number is not None:
            q |= Q(ticket_id=number)
        collections = collections.filter(q)
    else:
        collections = collections.none()
    return ticket, collections.order_by("ticket_id")
