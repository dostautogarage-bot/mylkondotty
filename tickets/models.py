from django.db import models
from django.utils.translation import gettext_lazy as _

from core.utils import format_ticket

# Coupons are printed in books of this many consecutively numbered coupons
# (book 1 = 00001-00050, book 2 = 00051-00100, ...).
BOOK_SIZE = 50


def book_of(number):
    return (int(number) - 1) // BOOK_SIZE + 1


class TicketStatus(models.TextChoices):
    AVAILABLE = "available", _("Available")
    DISTRIBUTED = "distributed", _("Distributed")


class Ticket(models.Model):
    """One row per pre-printed coupon (00001..total). The primary key *is* the
    coupon number, so coupon numbers are unique by construction.

    ``admin / panchayat / panchayat_coordinator / unit_coordinator`` store the
    assignment path. They are filled in progressively as the coupon's book moves down
    the hierarchy, and database CHECK constraints keep the path consistent.
    """

    number = models.PositiveIntegerField(primary_key=True)
    book = models.PositiveIntegerField(default=0, db_index=True)
    status = models.CharField(max_length=12, choices=TicketStatus.choices, default=TicketStatus.AVAILABLE)
    admin = models.ForeignKey("accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="admin_tickets")
    panchayat = models.ForeignKey("accounts.Panchayat", null=True, blank=True, on_delete=models.PROTECT, related_name="tickets")
    panchayat_coordinator = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="pc_tickets"
    )
    unit_coordinator = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.PROTECT, related_name="unit_tickets"
    )
    distributed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["number"]
        indexes = [
            models.Index(fields=["admin", "panchayat_coordinator"], name="tkt_admin_pc_idx"),
            models.Index(fields=["panchayat", "status"], name="tkt_panchayat_status_idx"),
            models.Index(fields=["panchayat_coordinator", "unit_coordinator"], name="tkt_pc_unit_idx"),
            models.Index(fields=["unit_coordinator", "status", "number"], name="tkt_unit_status_num_idx"),
            models.Index(fields=["admin", "status"], name="tkt_admin_status_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(number__gte=1),
                name="ticket_number_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(status__in=["available", "distributed"]),
                name="ticket_valid_status",
            ),
            # A valid allocation path: unit => pc => admin, and pc <=> panchayat.
            models.CheckConstraint(
                condition=models.Q(unit_coordinator__isnull=True) | models.Q(panchayat_coordinator__isnull=False),
                name="ticket_unit_requires_pc",
            ),
            models.CheckConstraint(
                condition=models.Q(panchayat_coordinator__isnull=True) | models.Q(admin__isnull=False),
                name="ticket_pc_requires_admin",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(panchayat_coordinator__isnull=True, panchayat__isnull=True)
                    | models.Q(panchayat_coordinator__isnull=False, panchayat__isnull=False)
                ),
                name="ticket_pc_iff_panchayat",
            ),
            # A coupon can only be distributed by the unit coordinator that holds it.
            models.CheckConstraint(
                condition=(
                    models.Q(status="available", distributed_at__isnull=True)
                    | models.Q(status="distributed", unit_coordinator__isnull=False, distributed_at__isnull=False)
                ),
                name="ticket_distributed_needs_unit",
            ),
        ]

    def __str__(self):
        return self.serial

    def save(self, *args, **kwargs):
        if not self.book:
            self.book = book_of(self.number)
        super().save(*args, **kwargs)

    @property
    def serial(self):
        return format_ticket(self.number)

    @property
    def is_distributed(self):
        return self.status == TicketStatus.DISTRIBUTED
