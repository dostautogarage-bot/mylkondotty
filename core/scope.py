"""Central place that defines *what each role is allowed to see*.

Every view and service obtains its data through these helpers so that scoping
is enforced in the database query itself (never only in templates).
"""
from django.db.models import Q

from accounts.models import Panchayat, Role, Unit, User
from collection.models import Collection, MoneySubmission, Recipient
from tickets.models import Ticket


def tickets_for(user):
    # Super Admin and Admins are not tied to a panchayat: they see every ticket.
    if user.role in (Role.SUPER_ADMIN, Role.ADMIN):
        return Ticket.objects.all()
    if user.role == Role.PANCHAYAT:
        return Ticket.objects.filter(panchayat_id=user.panchayat_id)
    if user.role == Role.UNIT:
        return Ticket.objects.filter(unit_coordinator_id=user.pk)
    return Ticket.objects.none()


def collections_for(user):
    if user.role in (Role.SUPER_ADMIN, Role.ADMIN):
        return Collection.objects.all()
    if user.role == Role.PANCHAYAT:
        return Collection.objects.filter(ticket__panchayat_id=user.panchayat_id)
    if user.role == Role.UNIT:
        return Collection.objects.filter(unit_coordinator_id=user.pk)
    return Collection.objects.none()


def submissions_for(user):
    """Money submissions visible to ``user`` (same reach as their collections)."""
    if user.role in (Role.SUPER_ADMIN, Role.ADMIN):
        return MoneySubmission.objects.all()
    if user.role == Role.PANCHAYAT:
        return MoneySubmission.objects.filter(unit_coordinator__panchayat_id=user.panchayat_id)
    if user.role == Role.UNIT:
        return MoneySubmission.objects.filter(unit_coordinator_id=user.pk)
    return MoneySubmission.objects.none()


def recipients_for(user):
    if user.role in (Role.SUPER_ADMIN, Role.ADMIN):
        return Recipient.objects.all()
    if user.role == Role.PANCHAYAT:
        return Recipient.objects.filter(unit_coordinator__panchayat_id=user.panchayat_id)
    if user.role == Role.UNIT:
        return Recipient.objects.filter(unit_coordinator_id=user.pk)
    return Recipient.objects.none()


def users_for(user, role=None):
    """Users whose accounts ``user`` may *view* (optionally filtered by role)."""
    if user.role == Role.SUPER_ADMIN:
        qs = User.objects.all()
    elif user.role == Role.ADMIN:
        # Admins share the details of every Admin and of all their subordinates.
        qs = User.objects.exclude(role=Role.SUPER_ADMIN)
    elif user.role == Role.PANCHAYAT:
        qs = User.objects.filter(
            Q(role__in=[Role.PANCHAYAT, Role.UNIT], panchayat_id=user.panchayat_id)
        )
    elif user.role == Role.UNIT:
        qs = User.objects.filter(pk=user.pk)
    else:
        qs = User.objects.none()
    if role:
        qs = qs.filter(role=role)
    return qs


def panchayats_for(user):
    if user.role in (Role.SUPER_ADMIN, Role.ADMIN):
        return Panchayat.objects.all()
    if user.role in (Role.PANCHAYAT, Role.UNIT):
        return Panchayat.objects.filter(pk=user.panchayat_id)
    return Panchayat.objects.none()


def units_for(user):
    """Units the user may see (and, except for Unit Coordinators, manage)."""
    if user.role in (Role.SUPER_ADMIN, Role.ADMIN):
        return Unit.objects.all()
    if user.role in (Role.PANCHAYAT, Role.UNIT):
        return Unit.objects.filter(panchayat_id=user.panchayat_id)
    return Unit.objects.none()


def manageable_users(user):
    """Accounts ``user`` may allocate tickets to.

    - Super Admin: all Admins
    - Admin: all Area Coordinators
    - Area Coordinator: all Unit Coordinators in their own panchayat
    """
    if user.role == Role.SUPER_ADMIN:
        return User.objects.filter(role=Role.ADMIN)
    if user.role == Role.ADMIN:
        return User.objects.filter(role=Role.PANCHAYAT)
    if user.role == Role.PANCHAYAT:
        return User.objects.filter(role=Role.UNIT, panchayat_id=user.panchayat_id)
    return User.objects.none()


def editable_users(user):
    """Accounts the user may edit / reset the password of / delete.

    Admin and Area Coordinator: their direct children. Super Admin: every account below it
    (Admins, Area Coordinators and Unit Coordinators), whoever created them.
    """
    if user.role == Role.SUPER_ADMIN:
        return User.objects.exclude(role=Role.SUPER_ADMIN)
    if user.role in (Role.ADMIN, Role.PANCHAYAT):
        return User.objects.filter(parent_id=user.pk)
    return User.objects.none()
