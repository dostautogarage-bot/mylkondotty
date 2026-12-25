from decimal import Decimal

from django.conf import settings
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


class HeroPoster(models.Model):
    """Posters/images uploaded by Admins to cycle alongside the green flag in the dashboard hero carousel."""

    title = models.CharField(
        _("Title (optional)"),
        max_length=120,
        blank=True,
        default="",
        help_text=_("Optional short caption or label for this poster."),
    )
    image = models.ImageField(
        _("Poster / Image"),
        upload_to="hero_posters/",
        help_text=_("Upload a poster or banner image (JPG, PNG, or WebP, max 5 MB)."),
    )
    display_order = models.PositiveIntegerField(
        _("Display order"),
        default=0,
        help_text=_("Lower numbers appear first in the carousel."),
    )
    is_active = models.BooleanField(
        _("Show in carousel"),
        default=True,
    )
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="uploaded_hero_posters",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["display_order", "id"]
        verbose_name = _("hero poster")
        verbose_name_plural = _("hero posters")

    def __str__(self):
        return self.title or f"Poster #{self.pk}"
