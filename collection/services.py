"""Recipient / collection business logic.

Coupon issuing
--------------
``record_collection`` runs inside one transaction. It
1. locks the Unit Coordinator's row (``SELECT ... FOR UPDATE`` on PostgreSQL),
2. re-checks the idempotency key (duplicate submission protection),
3. takes the coupon numbers the coordinator chose (any available coupon of the books they hold,
   in any order) or, when none are given, the lowest still-available numbers,
4. claims them with a conditional ``UPDATE ... WHERE status='available'`` and verifies
   the affected row count (so a coupon can never be issued twice, whatever the
   database's locking behaviour),
5. creates the recipient and one ``Collection`` per coupon.
Anything failing raises and rolls the whole transaction back, so a coupon is never
consumed by an entry that was not saved.
"""
from decimal import Decimal
from urllib.parse import quote

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone, translation
from django.utils.translation import gettext as _

from accounts.models import Role, User
from core.exceptions import ServiceError
from core.models import SiteSettings
from core.utils import format_ticket, whatsapp_digits
from tickets.models import Ticket, TicketStatus

from .models import Collection, MoneySubmission, Recipient, SubmissionStatus

MAX_TICKETS_PER_ENTRY = 50


def remaining_for(unit_user):
    return Ticket.objects.filter(unit_coordinator_id=unit_user.pk, status=TicketStatus.AVAILABLE).count()


@transaction.atomic
def record_collection(
    unit_user,
    *,
    recipient_data=None,
    recipient=None,
    collected_on,
    quantity=1,
    coupon_numbers=None,
    submission_key=None,
):
    """Create the recipient (or reuse an existing one) and issue fully-paid coupons.

    ``coupon_numbers`` are the exact coupons to issue (any available coupon of the coordinator's
    books); without them the ``quantity`` lowest available coupons are used.

    Returns ``(collections, created)``; ``created`` is False when the same
    ``submission_key`` had already been processed (double submit).
    """
    if unit_user.role != Role.UNIT:
        raise ServiceError(_("Only Unit Coordinators can record collections."), code="forbidden")
    if coupon_numbers:
        try:
            coupon_numbers = sorted({int(n) for n in coupon_numbers})
        except (TypeError, ValueError):
            raise ServiceError(_("Enter valid coupon numbers."))
        quantity = len(coupon_numbers)
    if not 1 <= quantity <= MAX_TICKETS_PER_ENTRY:
        raise ServiceError(_("Number of coupons must be between 1 and %(max)s.") % {"max": MAX_TICKETS_PER_ENTRY})

    price = SiteSettings.current_price()
    if price is None:
        raise ServiceError(_("The coupon price has not been set yet. Please contact the Super Admin."))

    if collected_on > timezone.localdate():
        raise ServiceError(_("The collection date cannot be in the future."))

    # Serialise this coordinator's entries.
    User.objects.select_for_update().filter(pk=unit_user.pk).first()
    if not Ticket.objects.filter(unit_coordinator_id=unit_user.pk).exists():
        raise ServiceError(_("No coupons have been assigned to you yet."))

    if submission_key:
        existing = list(
            Collection.objects.filter(submission_key=submission_key, unit_coordinator_id=unit_user.pk)
            .select_related("ticket", "recipient")
            .order_by("ticket_id")
        )
        if existing:
            return existing, False

    available = Ticket.objects.filter(unit_coordinator_id=unit_user.pk, status=TicketStatus.AVAILABLE)
    if coupon_numbers:
        numbers = sorted(available.filter(number__in=coupon_numbers).values_list("number", flat=True))
        if len(numbers) < len(coupon_numbers):
            bad = sorted(set(coupon_numbers) - set(numbers))
            raise ServiceError(
                _("These coupons are not available to you (not in your books, or already issued): %(n)s.")
                % {"n": ", ".join(format_ticket(n) for n in bad[:10]) + ("…" if len(bad) > 10 else "")},
                code="unavailable",
            )
    else:
        numbers = list(available.order_by("number").values_list("number", flat=True)[:quantity])
        if len(numbers) < quantity:
            raise ServiceError(
                _("Not enough coupons remaining. Remaining: %(n)s.") % {"n": len(numbers)}, code="no_tickets"
            )

    claimed = Ticket.objects.filter(
        number__in=numbers, unit_coordinator_id=unit_user.pk, status=TicketStatus.AVAILABLE
    ).update(status=TicketStatus.DISTRIBUTED, distributed_at=timezone.now())
    if claimed != len(numbers):
        raise ServiceError(_("Coupon assignment conflict. Please try again."), code="conflict")

    if recipient is not None:
        # Existing recipient: it must be one of *this* coordinator's recipients.
        if recipient.unit_coordinator_id != unit_user.pk:
            raise ServiceError(_("You cannot use this recipient."), code="forbidden")
    else:
        recipient = Recipient.objects.create(unit_coordinator=unit_user, **recipient_data)

    collections = []
    try:
        for number in numbers:
            collections.append(
                Collection.objects.create(
                    ticket_id=number,
                    recipient=recipient,
                    unit_coordinator=unit_user,
                    amount=price,
                    collected_on=collected_on,
                    submission_key=submission_key,
                )
            )
    except IntegrityError:
        raise ServiceError(_("Coupon assignment conflict. Please try again."), code="conflict")
    return collections, True


@transaction.atomic
def update_collection(user, collection_pk, *, recipient_data, collected_on):
    """A Unit Coordinator edits one of *their own* records; the Super Admin may edit any record."""
    if user.role not in (Role.UNIT, Role.SUPER_ADMIN):
        raise ServiceError(_("You cannot edit this record."), code="forbidden")
    qs = Collection.objects.select_for_update(of=("self",)).select_related("recipient", "ticket")
    if user.role == Role.UNIT:
        qs = qs.filter(unit_coordinator_id=user.pk)
    collection = qs.filter(pk=collection_pk).first()
    if collection is None:
        raise ServiceError(_("You cannot edit this record."), code="forbidden")

    if collected_on > timezone.localdate():
        raise ServiceError(_("The collection date cannot be in the future."))

    recipient = collection.recipient
    for field, value in recipient_data.items():
        setattr(recipient, field, value)
    recipient.save()

    collection.collected_on = collected_on
    collection.save()
    return collection


@transaction.atomic
def delete_collection(actor, collection_pk):
    """Super Admin removes a collection; its ticket becomes available again for the same coordinator.

    The recipient is removed too when this was their last ticket.
    """
    if actor.role != Role.SUPER_ADMIN:
        raise ServiceError(_("You cannot delete this record."), code="forbidden")
    collection = Collection.objects.select_for_update(of=("self",)).select_related("recipient").filter(pk=collection_pk).first()
    if collection is None:
        raise ServiceError(_("You cannot delete this record."), code="forbidden")
    ticket_id, recipient = collection.ticket_id, collection.recipient
    collection.delete()
    Ticket.objects.filter(pk=ticket_id).update(status=TicketStatus.AVAILABLE, distributed_at=None)
    if not recipient.collections.exists():
        recipient.delete()
    return ticket_id


@transaction.atomic
def update_recipient(actor, recipient_pk, recipient_data):
    """Super Admin edits a recipient's details."""
    if actor.role != Role.SUPER_ADMIN:
        raise ServiceError(_("You cannot edit this recipient."), code="forbidden")
    recipient = Recipient.objects.select_for_update().filter(pk=recipient_pk).first()
    if recipient is None:
        raise ServiceError(_("You cannot edit this recipient."), code="forbidden")
    for field, value in recipient_data.items():
        setattr(recipient, field, value)
    recipient.save()
    return recipient


@transaction.atomic
def delete_recipient(actor, recipient_pk):
    """Super Admin deletes a recipient together with all their collections (tickets are freed)."""
    if actor.role != Role.SUPER_ADMIN:
        raise ServiceError(_("You cannot delete this recipient."), code="forbidden")
    recipient = Recipient.objects.select_for_update().filter(pk=recipient_pk).first()
    if recipient is None:
        raise ServiceError(_("You cannot delete this recipient."), code="forbidden")
    numbers = list(recipient.collections.values_list("ticket_id", flat=True))
    recipient.collections.all().delete()
    Ticket.objects.filter(pk__in=numbers).update(status=TicketStatus.AVAILABLE, distributed_at=None)
    recipient.delete()
    return len(numbers)


# ------------------------------------------------------------ money submission
def money_summary(unit_user):
    """Money position of one Unit Coordinator.

    ``submitted`` = approved hand-overs, ``awaiting`` = requests the Admin has not decided yet,
    ``pending`` = collected but not yet submitted (includes ``awaiting``), ``requestable`` = what can still be requested.
    """
    collected = Collection.objects.filter(unit_coordinator_id=unit_user.pk).aggregate(t=Sum("amount"))["t"] or Decimal("0")
    sums = {
        row["status"]: row["t"]
        for row in MoneySubmission.objects.filter(unit_coordinator_id=unit_user.pk).values("status").annotate(t=Sum("amount"))
    }
    submitted = sums.get(SubmissionStatus.APPROVED, Decimal("0"))
    awaiting = sums.get(SubmissionStatus.PENDING, Decimal("0"))
    return {
        "collected": collected,
        "submitted": submitted,
        "awaiting": awaiting,
        "pending": collected - submitted,
        "requestable": collected - submitted - awaiting,
    }


@transaction.atomic
def request_submission(unit_user, *, amount, note="", submission_key=None, payment_screenshot=None):
    """A Unit Coordinator asks the Admin above them to approve a money hand-over.

    Returns ``(submission, created)``; ``created`` is False for a double submit of the same form.
    """
    if unit_user.role != Role.UNIT:
        raise ServiceError(_("Only Unit Coordinators can submit money."), code="forbidden")
    if not SiteSettings.is_payment_window_enabled():
        raise ServiceError(_("The payment window is currently closed. Please contact your Admin."), code="window_closed")
    User.objects.select_for_update().filter(pk=unit_user.pk).first()  # serialise this coordinator's requests
    if submission_key:
        existing = MoneySubmission.objects.filter(submission_key=submission_key, unit_coordinator_id=unit_user.pk).first()
        if existing:
            return existing, False
    try:
        amount = Decimal(amount).quantize(Decimal("0.01"))
    except Exception:
        raise ServiceError(_("Enter a valid amount."))
    if amount <= 0:
        raise ServiceError(_("Enter a valid amount."))
    parent = unit_user.parent
    admin = parent.parent if parent else None
    if admin is None or admin.role != Role.ADMIN:
        raise ServiceError(_("No Admin is linked to your account to approve this."), code="forbidden")
    requestable = money_summary(unit_user)["requestable"]
    if amount > requestable:
        raise ServiceError(
            _("You can submit at most ₹%(n)s now (collected money not yet submitted or awaiting approval).")
            % {"n": _plain_amount(max(requestable, Decimal("0")))},
            code="too_much",
        )
    submission = MoneySubmission.objects.create(
        unit_coordinator=unit_user,
        admin=admin,
        amount=amount,
        note=(note or "").strip(),
        payment_screenshot=payment_screenshot,
        submission_key=submission_key,
    )
    return submission, True


@transaction.atomic
def decide_submission(actor, submission_pk, *, approve):
    """Approve or reject a pending request. Only the Admin the request was addressed to may decide it;
    Super Admins and Area Coordinators have no part in the approval."""
    submission = (
        MoneySubmission.objects.select_for_update(of=("self",)).select_related("unit_coordinator")
        .filter(pk=submission_pk).first()
    )
    if actor.role != Role.ADMIN or submission is None or submission.admin_id != actor.pk:
        raise ServiceError(_("You cannot decide this request."), code="forbidden")
    if submission.status != SubmissionStatus.PENDING:
        raise ServiceError(_("This request has already been decided."), code="decided")
    submission.status = SubmissionStatus.APPROVED if approve else SubmissionStatus.REJECTED
    submission.decided_at = timezone.now()
    submission.decided_by = actor
    submission.save(update_fields=["status", "decided_at", "decided_by"])
    return submission


# ---------------------------------------------------------------- WhatsApp
def _apply_receipt_template(custom_template, replacements):
    msg = custom_template.strip()
    for placeholder, value in replacements.items():
        msg = msg.replace(placeholder, value)
    return msg


def _custom_receipt_template(language):
    site = SiteSettings.load()
    return (
        site.whatsapp_receipt_template_ml if (language == "ml" and site.whatsapp_receipt_template_ml)
        else site.whatsapp_receipt_template
    )


def build_receipt_message(collection, language=None):
    """Formatted receipt text from real database values (coupon serial = receipt reference)."""
    ticket = collection.ticket
    unit = collection.unit_coordinator
    language = language or translation.get_language() or "en"
    custom_template = _custom_receipt_template(language)

    if custom_template and custom_template.strip():
        return _apply_receipt_template(custom_template, {
            "{serial}": format_ticket(ticket.number),
            "{coupon}": format_ticket(ticket.number),
            "{recipient}": collection.recipient.name,
            "{name}": collection.recipient.name,
            "{amount}": _plain_amount(collection.amount),
            "{date}": collection.collected_on.strftime("%d-%m-%Y"),
            "{panchayat}": unit.panchayat.name if unit.panchayat else "",
            "{unit}": unit.unit_name,
            "{book}": str(ticket.book or ""),
            "{coordinator}": unit.full_name,
        })

    with translation.override(language):
        lines = [
            _("Youth League Kondotty Constituency "),
            _("Operational Fund"),
            "",
            _("Coupon Serial Number: %(v)s") % {"v": format_ticket(ticket.number)},
            _("Recipient Name: %(v)s") % {"v": collection.recipient.name},
            _("Amount Received: ₹%(v)s") % {"v": _plain_amount(collection.amount)},
            _("Payment Date: %(v)s") % {"v": collection.collected_on.strftime("%d-%m-%Y")},
            _("Panchayat: %(v)s") % {"v": unit.panchayat.name},
            _("Unit: %(v)s") % {"v": unit.unit_name},
            "",
            _("Thank you for your contribution."),
        ]
    return "\n".join(lines)


def build_combined_receipt_message(collections, language=None):
    """Formatted single receipt text for one or more coupons belonging to the same recipient."""
    collections = list(collections)
    if len(collections) == 1:
        return build_receipt_message(collections[0], language)

    first = collections[0]
    unit = first.unit_coordinator
    language = language or translation.get_language() or "en"
    custom_template = _custom_receipt_template(language)

    serials = ", ".join(format_ticket(c.ticket_id) for c in collections)
    books = ", ".join(dict.fromkeys(str(c.ticket.book) for c in collections if c.ticket.book))
    dates = ", ".join(dict.fromkeys(c.collected_on.strftime("%d-%m-%Y") for c in collections))
    total_amount = sum((c.amount for c in collections), Decimal("0"))

    if custom_template and custom_template.strip():
        return _apply_receipt_template(custom_template, {
            "{serial}": serials,
            "{coupon}": serials,
            "{recipient}": first.recipient.name,
            "{name}": first.recipient.name,
            "{amount}": _plain_amount(total_amount),
            "{date}": dates,
            "{panchayat}": unit.panchayat.name if unit.panchayat else "",
            "{unit}": unit.unit_name,
            "{book}": books,
            "{coordinator}": unit.full_name,
        })

    with translation.override(language):
        lines = [
            _("Youth League Kondotty Constituency "),
            _("Operational Fund"),
            "",
            _("Coupon Serial Numbers: %(v)s") % {"v": serials},
            _("Total Coupons: %(v)s") % {"v": len(collections)},
            _("Recipient Name: %(v)s") % {"v": first.recipient.name},
            _("Amount Received: ₹%(v)s") % {"v": _plain_amount(total_amount)},
            _("Payment Date: %(v)s") % {"v": dates},
            _("Panchayat: %(v)s") % {"v": unit.panchayat.name},
            _("Unit: %(v)s") % {"v": unit.unit_name},
            "",
            _("Thank you for your contribution."),
        ]
    return "\n".join(lines)


def _plain_amount(amount):
    amount = Decimal(amount)
    return f"{amount:.0f}" if amount == amount.to_integral() else f"{amount:.2f}"


def whatsapp_link(collection, language=None):
    number = whatsapp_digits(collection.recipient.whatsapp)
    return f"https://wa.me/{number}?text={quote(build_receipt_message(collection, language))}"


def combined_whatsapp_link(collections, language=None):
    collections = list(collections)
    number = whatsapp_digits(collections[0].recipient.whatsapp)
    return f"https://wa.me/{number}?text={quote(build_combined_receipt_message(collections, language))}"
