from django.db import models
from django.utils.translation import gettext_lazy as _

from core.utils import format_range


class Notification(models.Model):
    """In-app notification created when coupon books are assigned to a user."""

    recipient = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="notifications")
    sender = models.ForeignKey("accounts.User", on_delete=models.PROTECT, related_name="sent_notifications")
    # Lowest / highest coupon number of the assignment (older notifications describe one continuous range).
    start_number = models.PositiveIntegerField()
    end_number = models.PositiveIntegerField()
    # Book assignments: human readable list of the books (e.g. "1–10, 15") and the number of coupons.
    books = models.CharField(max_length=500, blank=True)
    coupon_count = models.PositiveIntegerField(default=0)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["recipient", "is_read", "-created_at"], name="notif_recipient_idx")]

    def __str__(self):
        return f"{self.recipient}: {self.range_display}"

    @property
    def range_display(self):
        return format_range(self.start_number, self.end_number)

    @property
    def count(self):
        return self.coupon_count or (self.end_number - self.start_number + 1)
