from decimal import Decimal

from django.core.validators import MinValueValidator
from django.db import models
from django.utils.translation import gettext_lazy as _


class SiteSettings(models.Model):
    """Singleton row holding application configuration (the coupon price and total coupons)."""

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
