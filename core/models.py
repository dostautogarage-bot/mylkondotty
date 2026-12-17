from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _


class SiteSettings(models.Model):
    """Singleton row holding application configuration (the coupon price, total coupons, payment QR code, and instructions)."""

    ticket_price = models.DecimalField(
        _("Coupon price (₹)"),
        max_digits=10,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
        help_text=_("Same price for every coupon. Leave unset until the price is confirmed."),
    )
    # Coupons are generated in books of ``tickets.models.BOOK_SIZE``; the total is a multiple of it.
    total_coupons = models.PositiveIntegerField(_("Total coupons"), default=30000)
    account_holder_name = models.CharField(
        _("Account holder name"),
        max_length=150,
        blank=True,
        default="",
        help_text=_("Bank account / UPI account holder name for Unit Coordinators to verify when making payments."),
    )
    qr_code = models.ImageField(
        _("Payment QR code"),
        upload_to="qr_codes/",
        null=True,
        blank=True,
        help_text=_("Upload a QR code image (UPI / Bank transfer) for Unit Coordinators to make payments."),
    )
    payment_instructions = models.TextField(
        _("Payment instructions"),
        blank=True,
        default="",
        help_text=_("Instructions describing how Unit Coordinators should make payments."),
    )
    payment_window_enabled = models.BooleanField(
        _("Payment window enabled"),
        default=True,
        help_text=_("Allow Unit Coordinators to submit collected money. When unchecked, the payment window is closed."),
    )
    whatsapp_receipt_template = models.TextField(
        _("WhatsApp receipt template (English)"),
        blank=True,
        default="",
        help_text=_("Custom WhatsApp receipt message template. Available placeholders: {serial}, {recipient}, {amount}, {date}, {panchayat}, {unit}, {coordinator}, {book}."),
    )
    whatsapp_receipt_template_ml = models.TextField(
        _("WhatsApp receipt template (Malayalam)"),
        blank=True,
        default="",
        help_text=_("Custom Malayalam WhatsApp receipt message template. Available placeholders: {serial}, {recipient}, {amount}, {date}, {panchayat}, {unit}, {coordinator}, {book}."),
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "site settings"
        verbose_name_plural = "site settings"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(ticket_price__isnull=True) | models.Q(ticket_price__gt=0),
                name="site_price_positive",
            ),
        ]

    def __str__(self):
        return "Site settings"

    @classmethod
    def load(cls):
        obj, _created = cls.objects.get_or_create(pk=1)
        return obj

    @classmethod
    def current_total(cls):
        return cls.load().total_coupons

    @classmethod
    def current_price(cls):
        return cls.load().ticket_price

    @classmethod
    def is_payment_window_enabled(cls):
        return cls.load().payment_window_enabled
