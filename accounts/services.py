"""Business logic for accounts and panchayats (kept out of the views)."""
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError
from django.utils.translation import gettext as _

from core.exceptions import ServiceError
from core.scope import editable_users, units_for
from core.utils import clean_text, name_key

from tickets.services import holds_coupons

from .models import CHILD_ROLE, Panchayat, Role, Unit, User


def username_taken(username):
    return User.objects.filter(username__iexact=username).exists()


def find_panchayat_by_name(name):
    return Panchayat.objects.filter(name_key=name_key(name)).first()


@transaction.atomic
def create_panchayat(actor, name, kind=Panchayat.Kind.PANCHAYAT):
    """Create a panchayat / municipality. It is not tied to any Admin."""
    if actor.role not in (Role.SUPER_ADMIN, Role.ADMIN):
        raise ServiceError(_("Only an Admin can create panchayats."))
    name = clean_text(name)
    if not name:
        raise ServiceError(_("Panchayat name is required."))
    if find_panchayat_by_name(name):
        raise ServiceError(_("A panchayat with this name already exists. Select the existing panchayat instead."))
    try:
        with transaction.atomic():
            return Panchayat.objects.create(name=name, kind=kind)
    except IntegrityError:
        raise ServiceError(_("A panchayat with this name already exists. Select the existing panchayat instead."))


@transaction.atomic
def delete_panchayat(actor, panchayat_pk):
    """Super Admin only. Refused while coordinators or tickets still belong to the panchayat."""
    if actor.role != Role.SUPER_ADMIN:
        raise ServiceError(_("You cannot delete this panchayat."), code="forbidden")
    panchayat = Panchayat.objects.filter(pk=panchayat_pk).first()
    if panchayat is None:
        raise ServiceError(_("You cannot delete this panchayat."), code="forbidden")
    if User.objects.filter(panchayat_id=panchayat.pk).exists():
        raise ServiceError(
            _("“%(p)s” still has coordinators. Delete them before deleting this panchayat.") % {"p": panchayat.name},
            code="has_users",
        )
    try:
        with transaction.atomic():
            panchayat.delete()
    except ProtectedError:
        raise ServiceError(
            _("“%(p)s” has coupons assigned and cannot be deleted.") % {"p": panchayat.name}, code="protected"
        )
    return panchayat


@transaction.atomic
def rename_panchayat(admin, panchayat, new_name, kind=None):
    if admin.role not in (Role.SUPER_ADMIN, Role.ADMIN):
        raise ServiceError(_("You cannot modify this panchayat."))
    new_name = clean_text(new_name)
    if not new_name:
        raise ServiceError(_("Panchayat name is required."))
    clash = Panchayat.objects.filter(name_key=name_key(new_name)).exclude(pk=panchayat.pk)
    if clash.exists():
        raise ServiceError(_("A panchayat with this name already exists. Select the existing panchayat instead."))
    panchayat.name = new_name
    if kind:
        panchayat.kind = kind
    try:
        with transaction.atomic():
            panchayat.save()
    except IntegrityError:
        raise ServiceError(_("A panchayat with this name already exists. Select the existing panchayat instead."))
    return panchayat


def _panchayat_manageable_by(actor, panchayat):
    if actor.role in (Role.SUPER_ADMIN, Role.ADMIN):
        return True
    if actor.role == Role.PANCHAYAT:
        return panchayat.pk == actor.panchayat_id
    return False


@transaction.atomic
def create_unit(actor, panchayat, name):
    """Super Admin / Admin (any panchayat) or Area Coordinator (own panchayat)."""
    if not _panchayat_manageable_by(actor, panchayat):
        raise ServiceError(_("You cannot add units to this panchayat."), code="forbidden")
    name = clean_text(name)
    if not name:
        raise ServiceError(_("Unit name is required."))
    if Unit.objects.filter(panchayat=panchayat, name_key=name_key(name)).exists():
        raise ServiceError(_("A unit with this name already exists in this panchayat. Select the existing unit instead."))
    try:
        with transaction.atomic():
            return Unit.objects.create(panchayat=panchayat, name=name)
    except IntegrityError:
        raise ServiceError(_("A unit with this name already exists in this panchayat. Select the existing unit instead."))


@transaction.atomic
def rename_unit(actor, unit_pk, new_name):
    unit = units_for(actor).filter(pk=unit_pk).first() if actor.role != Role.UNIT else None
    if unit is None:
        raise ServiceError(_("You cannot modify this unit."), code="forbidden")
    new_name = clean_text(new_name)
    if not new_name:
        raise ServiceError(_("Unit name is required."))
    if Unit.objects.filter(panchayat_id=unit.panchayat_id, name_key=name_key(new_name)).exclude(pk=unit.pk).exists():
        raise ServiceError(_("A unit with this name already exists in this panchayat. Select the existing unit instead."))
    unit.name = new_name
    try:
        with transaction.atomic():
            unit.save()
    except IntegrityError:
        raise ServiceError(_("A unit with this name already exists in this panchayat. Select the existing unit instead."))
    return unit


@transaction.atomic
def delete_unit(actor, unit_pk):
    """Refused while any Unit Coordinator is still assigned to the unit."""
    unit = units_for(actor).filter(pk=unit_pk).first() if actor.role != Role.UNIT else None
    if unit is None:
        raise ServiceError(_("You cannot delete this unit."), code="forbidden")
    if User.objects.filter(unit_id=unit.pk).exists():
        raise ServiceError(
            _("“%(u)s” still has a Unit Coordinator assigned. Reassign or delete them first.") % {"u": unit.name},
            code="has_users",
        )
    try:
        with transaction.atomic():
            unit.delete()
    except ProtectedError:
        raise ServiceError(_("“%(u)s” has related records and cannot be deleted.") % {"u": unit.name}, code="protected")
    return unit


def _resolve_unit(actor, panchayat, unit, new_unit_name):
    """The Unit a coordinator is assigned to: an existing one of ``panchayat`` or a newly created one."""
    if unit is not None:
        # Never trust a submitted unit: it must belong to the coordinator's panchayat.
        if unit.panchayat_id != panchayat.pk:
            raise ServiceError(_("Select a unit from this panchayat."))
        return unit
    if clean_text(new_unit_name):
        return create_unit(actor, panchayat, new_unit_name)
    raise ServiceError(_("Select an existing unit or enter a new unit name."))


@transaction.atomic
def create_subordinate(
    creator, *, username, password, full_name, panchayat=None, new_panchayat_name=None,
    unit=None, new_unit_name="", on_behalf_of=None, phone="", address="",
    new_panchayat_kind=None, designation="", has_admin_readonly=False,
):
    """Create the next-level account below ``creator``.

    Super Admin -> Admin, Admin -> Area Coordinator, Area Coordinator -> Unit Coordinator.
    The parent is the creator, except that a Super Admin may create a Area Coordinator / Unit
    Coordinator *on behalf of* an Admin / Area Coordinator (``on_behalf_of`` becomes the parent).
    """
    if on_behalf_of is not None:
        if creator.role != Role.SUPER_ADMIN or on_behalf_of.role not in (Role.ADMIN, Role.PANCHAYAT):
            raise ServiceError(_("You are not allowed to create accounts."))
        creator = on_behalf_of
    child_role = CHILD_ROLE.get(creator.role)
    if child_role is None:
        raise ServiceError(_("You are not allowed to create accounts."))
    username = (username or "").strip()
    if not username:
        raise ServiceError(_("Username is required."))
    if username_taken(username):
        raise ServiceError(_("This username is already taken."))
    try:
        validate_password(password)
    except ValidationError as exc:
        raise ServiceError(" ".join(exc.messages))

    fields = {
        "username": username, "full_name": full_name, "role": child_role, "parent": creator,
        "designation": clean_text(designation), "phone": phone or "", "address": clean_text(address),
    }

    if child_role == Role.PANCHAYAT:
        fields["has_admin_readonly"] = bool(has_admin_readonly)
        if panchayat is not None:
            fields["panchayat"] = panchayat
        elif new_panchayat_name:
            fields["panchayat"] = create_panchayat(creator, new_panchayat_name, new_panchayat_kind or Panchayat.Kind.PANCHAYAT)
        else:
            raise ServiceError(_("Select an existing panchayat or enter a new panchayat name."))
    elif child_role == Role.UNIT:
        fields["panchayat"] = creator.panchayat
        # ``creator`` is the Area Coordinator here (also when the Super Admin acts on behalf of one).
        fields["unit"] = _resolve_unit(creator, creator.panchayat, unit, new_unit_name)

    user = User(**fields)
    user.set_password(password)
    try:
        with transaction.atomic():
            user.save()
    except IntegrityError:
        raise ServiceError(_("This username is already taken."))
    return user


@transaction.atomic
def reset_password(actor, target_pk, new_password):
    """The immediate parent resets a child's password. Nobody else can."""
    target = editable_users(actor).filter(pk=target_pk).first()
    if target is None:
        raise ServiceError(_("You cannot reset the password of this account."), code="forbidden")
    try:
        validate_password(new_password, target)
    except ValidationError as exc:
        raise ServiceError(" ".join(exc.messages))
    target.set_password(new_password)
    target.save(update_fields=["password"])
    return target


@transaction.atomic
def update_account(
    actor, target_pk, *, full_name, username, unit=None, new_unit_name="", phone="", address="", designation="",
    has_admin_readonly=None,
):
    """The immediate parent edits a child's name / username / contact details (and the assigned unit for Unit Coordinators)."""
    target = editable_users(actor).filter(pk=target_pk).first()
    if target is None:
        raise ServiceError(_("You cannot edit this account."), code="forbidden")
    full_name = clean_text(full_name)
    username = (username or "").strip()
    if not full_name:
        raise ServiceError(_("Full name is required."))
    if not username:
        raise ServiceError(_("Username is required."))
    if User.objects.filter(username__iexact=username).exclude(pk=target.pk).exists():
        raise ServiceError(_("This username is already taken."))
    target.full_name = full_name
    target.username = username
    target.designation = clean_text(designation)
    target.phone = phone or ""
    target.address = clean_text(address)
    if target.role == Role.UNIT:
        target.unit = _resolve_unit(actor, target.panchayat, unit, new_unit_name)
    elif target.role == Role.PANCHAYAT and has_admin_readonly is not None:
        target.has_admin_readonly = bool(has_admin_readonly)
    try:
        with transaction.atomic():
            target.save()
    except IntegrityError:
        raise ServiceError(_("This username is already taken."))
    return target


@transaction.atomic
def delete_account(actor, target_pk):
    """The immediate parent deletes a child account (Admin / Area Coordinator / Unit Coordinator).

    Refused while the account still holds coupon books (they must be released first) or still
    has subordinate accounts.
    """
    target = editable_users(actor).filter(pk=target_pk).first()
    if target is None:
        raise ServiceError(_("You cannot delete this account."), code="forbidden")
    if holds_coupons(target):
        raise ServiceError(
            _("“%(u)s” has coupons assigned. Release the books before deleting this account.")
            % {"u": target.full_name},
            code="has_allocation",
        )
    if User.objects.filter(parent_id=target.pk).exists():
        raise ServiceError(
            _("“%(u)s” still has subordinate accounts. Delete them before deleting this account.")
            % {"u": target.full_name},
            code="has_children",
        )
    try:
        with transaction.atomic():
            target.delete()
    except ProtectedError:
        raise ServiceError(
            _("“%(u)s” has related records and cannot be deleted.") % {"u": target.full_name},
            code="protected",
        )
    return target
