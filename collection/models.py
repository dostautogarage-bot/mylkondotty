from decimal import Decimal

from django.db import models
from django.utils.translation import gettext_lazy as _


class Recipient(models.Model):
    """A person who bought tickets. No login. One recipient can hold many tickets."""

    unit_coordinator = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="recipients")
    name = models.CharField(_("Recipient name"), max_length=150)
    phone = models.CharField(_("Phone number"), max_length=20)
    whatsapp = models.CharField(_("WhatsApp number"), max_length=20)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["unit_coordinator", "name"], name="rcp_unit_name_idx"),
            models.Index(fields=["phone"], name="rcp_phone_idx"),
            models.Index(fields=["whatsapp"], name="rcp_whatsapp_idx"),
        ]

    def __str__(self):
        return self.name


class Collection(models.Model):
    """Full payment for exactly one ticket. ``ticket`` is one-to-one, so a ticket
    can be distributed at most once (enforced by the database)."""

    ticket = models.OneToOneField("tickets.Ticket", on_delete=models.PROTECT, related_name="collection")
    recipient = models.ForeignKey(Recipient, on_delete=models.PROTECT, related_name="collections")
    unit_coordinator = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="collections")
    amount = models.DecimalField(_("Amount collected"), max_digits=10, decimal_places=2)
    collected_on = models.DateField(_("Collection date"))
    # Idempotency token for a form submission (prevents duplicate submissions).
    submission_key = models.UUIDField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-ticket_id"]
        indexes = [
            models.Index(fields=["unit_coordinator", "-created_at"], name="col_unit_created_idx"),
            models.Index(fields=["collected_on"], name="col_date_idx"),
            models.Index(fields=["submission_key"], name="col_submission_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=Decimal("0")), name="collection_amount_positive"),
        ]

    def __str__(self):
        return f"{self.ticket_id:05d} – {self.recipient}"


class SubmissionStatus(models.TextChoices):
    PENDING = "pending", _("Awaiting approval")
    APPROVED = "approved", _("Approved")
    REJECTED = "rejected", _("Rejected")


class MoneySubmission(models.Model):
    """A Unit Coordinator's request to hand over collected money. Only the Admin above the unit's
    Area Coordinator can approve or reject it (``admin`` is that Admin, fixed when the request is made)."""

    unit_coordinator = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="money_submissions")
    admin = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="money_approvals")
    amount = models.DecimalField(_("Amount"), max_digits=12, decimal_places=2)
    note = models.CharField(_("Note"), max_length=200, blank=True)
    payment_screenshot = models.ImageField(
        _("Payment screenshot"),
        upload_to="payment_screenshots/",
        null=True,
        blank=True,
        help_text=_("Optional screenshot of the payment receipt or transaction confirmation."),
    )
    status = models.CharField(_("Status"), max_length=10, choices=SubmissionStatus.choices, default=SubmissionStatus.PENDING)
    # Idempotency token for a form submission (prevents duplicate requests).
    submission_key = models.UUIDField(null=True, blank=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    decided_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="money_decisions"
    )

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["admin", "status"], name="sub_admin_status_idx"),
            models.Index(fields=["unit_coordinator", "status"], name="sub_unit_status_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=Decimal("0")), name="submission_amount_positive"),
            models.CheckConstraint(
                condition=models.Q(status__in=[s.value for s in SubmissionStatus]), name="submission_valid_status"
            ),
        ]

    def __str__(self):
        return f"{self.unit_coordinator} – {self.amount}"

