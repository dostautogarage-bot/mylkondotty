import uuid
from datetime import date, timedelta
from decimal import Decimal
from urllib.parse import parse_qs, unquote, urlparse

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import translation

from collection import services as col
from collection.models import Collection, Recipient
from core.exceptions import ServiceError
from core.models import SiteSettings
from tickets.models import Ticket, TicketStatus

from .helpers import BaseCase

FORM = {
    "name": "Mohammed", "phone": "9876543210", "whatsapp": "98765 43210",
    "quantity": 1,
    "collected_on": date.today().isoformat(),
}


class ChooseCouponTests(BaseCase):
    """Unit Coordinators may issue any available coupon from their own books, in any order."""

    def numbers(self, cols):
        return [c.ticket_id for c in cols]

    def test_any_order_from_assigned_books(self):
        cols, _ = self.entry(self.u1a, coupon_numbers=[57, 3, 100])
        self.assertEqual(sorted(self.numbers(cols)), [3, 57, 100])
        for n in (3, 57, 100):
            self.assertEqual(Ticket.objects.get(number=n).status, TicketStatus.DISTRIBUTED)
        # the automatic picker now skips the used ones
        cols, _ = self.entry(self.u1a, "Next")
        self.assertEqual(self.numbers(cols), [1])

    def test_duplicate_issuance_refused(self):
        self.entry(self.u1a, coupon_numbers=[10])
        with self.assertRaises(ServiceError):
            self.entry(self.u1a, "Other", coupon_numbers=[10])
        self.assertEqual(Collection.objects.filter(ticket_id=10).count(), 1)

    def test_repeated_number_in_one_entry_issued_once(self):
        cols, _ = self.entry(self.u1a, coupon_numbers=[5, 5])
        self.assertEqual(self.numbers(cols), [5])
        self.assertEqual(Collection.objects.filter(ticket_id=5).count(), 1)

    def test_coupon_from_other_units_book_refused(self):
        for number in (101, 3001, 6001, 30000):  # not in u1a's books 1-2
            with self.assertRaises(ServiceError, msg=number):
                self.entry(self.u1a, coupon_numbers=[number])
        self.assertFalse(Collection.objects.exists())
        self.assertFalse(Ticket.objects.filter(status=TicketStatus.DISTRIBUTED).exists())

    def test_one_bad_number_rejects_whole_entry(self):
        with self.assertRaises(ServiceError):
            self.entry(self.u1a, coupon_numbers=[2, 3, 3001])
        self.assertFalse(Collection.objects.exists())

    def test_same_submission_key_is_idempotent(self):
        key = uuid.uuid4()
        cols, created = self.entry(self.u1a, coupon_numbers=[42], key=key)
        again, created2 = self.entry(self.u1a, coupon_numbers=[42], key=key)
        self.assertTrue(created)
        self.assertFalse(created2)
        self.assertEqual(self.numbers(cols), self.numbers(again))
        self.assertEqual(Collection.objects.count(), 1)

    def test_form_selects_numbers_and_quantity_follows(self):
        self.login(self.u1a)
        data = {**FORM, "quantity": "", "coupon_numbers": "7, 20-21", "submission_key": str(uuid.uuid4())}
        r = self.client.post(reverse("collection:create"), data)
        self.assertEqual(r.status_code, 302)
        self.assertEqual(sorted(Collection.objects.values_list("ticket_id", flat=True)), [7, 20, 21])

    def test_form_rejects_unavailable_number(self):
        self.login(self.u1a)
        data = {**FORM, "quantity": "", "coupon_numbers": "3001", "submission_key": str(uuid.uuid4())}
        r = self.client.post(reverse("collection:create"), data)
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "not available to you")
        self.assertFalse(Collection.objects.exists())

    def test_form_page_lists_available_coupons(self):
        self.login(self.u1a)
        r = self.client.get(reverse("collection:create"))
        self.assertContains(r, 'data-coupon-chip="1"')
        self.assertNotContains(r, 'data-coupon-chip="3001"')


class AutoAssignmentTests(BaseCase):
    def test_next_available_ticket_assigned_automatically(self):
        cols, created = self.entry(self.u1a)
        self.assertTrue(created)
        self.assertEqual(cols[0].ticket_id, 1)
        cols, _ = self.entry(self.u1a, "B")
        self.assertEqual(cols[0].ticket_id, 2)
        t = Ticket.objects.get(number=1)
        self.assertEqual(t.status, TicketStatus.DISTRIBUTED)
        self.assertIsNotNone(t.distributed_at)

    def test_counts_after_entries(self):
        for _ in range(40):
            self.entry(self.u1a)
        self.entry(self.u1a)
        self.login(self.u1a)
        r = self.client.get(reverse("dashboard:home"))
        ctx = r.context
        self.assertEqual((ctx["allocated"], ctx["distributed"], ctx["remaining"]), (100, 41, 59))
        self.assertEqual(ctx["amount"], Decimal("4100.00"))

    def test_multiple_tickets_for_one_recipient(self):
        cols, _ = self.entry(self.u1a, "Mohammed", quantity=3)
        self.assertEqual([c.ticket_id for c in cols], [1, 2, 3])
        self.assertEqual(len({c.recipient_id for c in cols}), 1)
        self.assertEqual(Recipient.objects.count(), 1)
        self.assertEqual(cols[0].recipient.collections.count(), 3)

    def test_add_tickets_for_existing_recipient(self):
        cols, _ = self.entry(self.u1a)
        again, _ = col.record_collection(self.u1a, recipient=cols[0].recipient,
                                         collected_on=date.today(), quantity=2)
        self.assertEqual([c.ticket_id for c in again], [2, 3])
        self.assertEqual(Recipient.objects.count(), 1)

    def test_cannot_reuse_another_units_recipient(self):
        other, _ = self.entry(self.u1b)
        with self.assertRaises(ServiceError):
            col.record_collection(self.u1a, recipient=other[0].recipient, collected_on=date.today())
        self.assertEqual(Ticket.objects.filter(unit_coordinator=self.u1a, status="distributed").count(), 0)

    def test_stays_inside_own_range_and_exhaustion(self):
        self.entry(self.u1a, quantity=100)
        self.assertEqual(Ticket.objects.filter(unit_coordinator=self.u1a, status="distributed").count(), 100)
        with self.assertRaises(ServiceError):
            self.entry(self.u1a)
        self.assertEqual(Collection.objects.filter(unit_coordinator=self.u1a).count(), 100)
        # u1a never touches tickets that belong to other units
        self.assertEqual(Ticket.objects.get(number=3001).status, "available")

    def test_not_enough_tickets_assigns_nothing(self):
        self.entry(self.u1a, quantity=98)
        with self.assertRaises(ServiceError):
            self.entry(self.u1a, quantity=5)
        self.assertEqual(Ticket.objects.filter(unit_coordinator=self.u1a, status="distributed").count(), 98)

    def test_failed_save_does_not_consume_ticket(self):
        with self.assertRaises(ServiceError):
            self.entry(self.u1a, collected_on=date(2099, 1, 1))
        self.assertEqual(Ticket.objects.filter(status="distributed").count(), 0)
        self.assertEqual(Recipient.objects.count(), 0)

    def test_rollback_if_collection_creation_fails_midway(self):
        from unittest import mock
        with mock.patch.object(Collection.objects, "create", side_effect=IntegrityError("boom")):
            with self.assertRaises(ServiceError):
                self.entry(self.u1a, quantity=2)
        self.assertEqual(Ticket.objects.filter(status="distributed").count(), 0)
        self.assertEqual(Recipient.objects.count(), 0)

    def test_only_unit_coordinator_records(self):
        with self.assertRaises(ServiceError):
            self.entry(self.pc1a)

    def test_unit_without_allocation_cannot_record(self):
        from .helpers import make_user
        from accounts.models import Role
        fresh = make_user("fresh", Role.UNIT, self.pc1a, self.p1, "Fresh")
        with self.assertRaises(ServiceError):
            self.entry(fresh)

    def test_one_collection_per_ticket_db_constraint(self):
        cols, _ = self.entry(self.u1a)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Collection.objects.create(ticket_id=cols[0].ticket_id, recipient=cols[0].recipient, unit_coordinator=self.u1a,
                                      amount=100, collected_on=date.today())

    def test_duplicate_submission_key_is_idempotent(self):
        import uuid
        key = uuid.uuid4()
        a, created_a = self.entry(self.u1a, key=key)
        b, created_b = self.entry(self.u1a, key=key)
        self.assertTrue(created_a)
        self.assertFalse(created_b)
        self.assertEqual([c.pk for c in a], [c.pk for c in b])
        self.assertEqual(Collection.objects.count(), 1)

    def test_double_post_via_view_creates_one_entry(self):
        import uuid
        self.login(self.u1a)
        data = {**FORM, "submission_key": str(uuid.uuid4())}
        r1 = self.client.post(reverse("collection:create"), data)
        r2 = self.client.post(reverse("collection:create"), data)
        self.assertEqual(r1.status_code, 302)
        self.assertEqual(r2.status_code, 302)
        self.assertEqual(Collection.objects.count(), 1)


class CollectionValidationTests(BaseCase):
    def post(self, **overrides):
        import uuid
        self.login(self.u1a)
        return self.client.post(reverse("collection:create"), {**FORM, "submission_key": str(uuid.uuid4()), **overrides})

    def test_collection_saved_with_fixed_amount(self):
        r = self.post()
        self.assertEqual(r.status_code, 302)
        c = Collection.objects.get()
        self.assertEqual(c.amount, Decimal("100.00"))

    def test_amount_cannot_be_submitted_or_partial(self):
        r = self.post(amount="10", amount_paid="10")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Collection.objects.get().amount, Decimal("100.00"))  # always the fixed price

    def test_amount_equals_price_for_each_ticket(self):
        self.post(quantity=3)
        self.assertEqual(set(Collection.objects.values_list("amount", flat=True)), {Decimal("100.00")})

    def test_db_rejects_non_positive_amount(self):
        cols, _ = self.entry(self.u1a)
        c = cols[0]
        with self.assertRaises(IntegrityError), transaction.atomic():
            Collection.objects.filter(pk=c.pk).update(amount=0)

    def test_required_fields(self):
        for field in ("name", "phone", "whatsapp", "collected_on"):
            r = self.post(**{field: ""})
            self.assertEqual(r.status_code, 200, field)
        self.assertEqual(Collection.objects.count(), 0)

    def test_no_address_needed(self):
        from django.urls import reverse
        self.login(self.u1a)
        r = self.client.get(reverse("collection:create"))
        self.assertNotContains(r, 'name="address"')
        self.assertEqual(self.post().status_code, 302)  # entry works without an address
        self.assertFalse(hasattr(Recipient.objects.get(), "address"))

    def test_phone_validation(self):
        for bad in ("12345", "abcdefghij", "5876543210", "+0123456789", "98765432101234"):
            self.assertEqual(self.post(phone=bad).status_code, 200, bad)
            self.assertEqual(self.post(whatsapp=bad).status_code, 200, bad)
        self.assertEqual(Collection.objects.count(), 0)
        self.assertEqual(self.post(phone="+971501234567", whatsapp="098765-43210").status_code, 302)
        r = Recipient.objects.get()
        self.assertEqual((r.phone, r.whatsapp), ("+971501234567", "+919876543210"))

    def test_future_date_rejected(self):
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        self.assertEqual(self.post(collected_on=tomorrow).status_code, 200)

    def test_malayalam_text_supported(self):
        r = self.post(name="മുഹമ്മദ് ഫനീഷ്")
        self.assertEqual(r.status_code, 302)
        rec = Recipient.objects.get()
        self.assertEqual(rec.name, "മുഹമ്മദ് ഫനീഷ്")

    def test_entry_blocked_until_price_set(self):
        SiteSettings.objects.update(ticket_price=None)
        r = self.post()
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Collection.objects.count(), 0)
        self.assertEqual(Ticket.objects.filter(status="distributed").count(), 0)

    def test_price_change_does_not_alter_existing_collections(self):
        self.entry(self.u1a)
        SiteSettings.objects.update(ticket_price=Decimal("150.00"))
        self.entry(self.u1a)
        self.assertEqual(list(Collection.objects.order_by("ticket_id").values_list("amount", flat=True)),
                         [Decimal("100.00"), Decimal("150.00")])


class EditPermissionTests(BaseCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.ca = cls.entry(cls.u1a, "Alice")[0][0]
        cls.cb = cls.entry(cls.u1b, "Bob")[0][0]

    def payload(self, **kw):
        return {"name": "Alice Edited", "phone": "9876543210", "whatsapp": "9876543210",
                "collected_on": date.today().isoformat(), **kw}

    def test_owner_can_edit(self):
        self.login(self.u1a)
        r = self.client.post(reverse("collection:edit", args=[self.ca.pk]), self.payload())
        self.assertEqual(r.status_code, 302)
        self.ca.refresh_from_db()
        self.assertEqual(self.ca.recipient.name, "Alice Edited")
        self.assertEqual(self.ca.ticket_id, 1)                # ticket never changes
        self.assertEqual(self.ca.amount, Decimal("100.00"))   # amount never changes

    def test_edit_cannot_change_ticket_or_amount_or_owner(self):
        self.login(self.u1a)
        self.client.post(reverse("collection:edit", args=[self.ca.pk]),
                         self.payload(amount="1", ticket="5", ticket_id="5", unit_coordinator=self.u1b.pk))
        self.ca.refresh_from_db()
        self.assertEqual((self.ca.ticket_id, self.ca.amount, self.ca.unit_coordinator_id), (1, Decimal("100.00"), self.u1a.pk))

    def test_cannot_edit_others_record(self):
        self.login(self.u1a)
        self.assertEqual(self.client.get(reverse("collection:edit", args=[self.cb.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("collection:edit", args=[self.cb.pk]), self.payload()).status_code, 404)
        self.cb.refresh_from_db()
        self.assertEqual(self.cb.recipient.name, "Bob")
        with self.assertRaises(ServiceError):
            col.update_collection(self.u1a, self.cb.pk, recipient_data={"name": "x"}, collected_on=date.today())

    def test_only_unit_and_super_can_edit(self):
        for user in (self.pc1a, self.admin1):
            self.login(user)
            self.assertEqual(self.client.get(reverse("collection:edit", args=[self.ca.pk])).status_code, 403)
            self.assertEqual(self.client.post(reverse("collection:edit", args=[self.ca.pk]), self.payload()).status_code, 403)
        self.login(self.super)
        self.assertEqual(self.client.get(reverse("collection:edit", args=[self.ca.pk])).status_code, 200)

    def test_only_super_can_delete(self):
        for user in (self.u1a, self.pc1a, self.admin1):
            self.login(user)
            self.assertEqual(self.client.post(reverse("collection:delete", args=[self.ca.pk])).status_code, 403)
        self.assertEqual(Collection.objects.count(), 2)
        self.login(self.u1a)
        self.assertEqual(self.client.post(f"/collections/{self.ca.pk}/remove/").status_code, 404)

    def test_edit_updates_timestamp(self):
        before = self.ca.updated_at
        self.login(self.u1a)
        self.client.post(reverse("collection:edit", args=[self.ca.pk]), self.payload())
        self.ca.refresh_from_db()
        self.assertGreater(self.ca.updated_at, before)


class WhatsAppReceiptTests(BaseCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.c = cls.entry(cls.u1a, "Mohammed")[0][0]

    def test_english_message_uses_database_values(self):
        msg = col.build_receipt_message(self.c, "en")
        self.assertIn("Youth League Kondotty Constituency ", msg)
        self.assertIn("Operational Fund", msg)
        self.assertIn("Coupon Serial Number: 00001", msg)
        self.assertIn("Recipient Name: Mohammed", msg)
        self.assertIn("Amount Received: ₹100", msg)
        self.assertIn(f"Payment Date: {date.today():%d-%m-%Y}", msg)
        self.assertIn("Panchayat: Kondotty", msg)
        self.assertIn("Unit: Unit 1A", msg)
        self.assertIn("Thank you for your contribution.", msg)

    def test_malayalam_message(self):
        msg = col.build_receipt_message(self.c, "ml")
        self.assertIn("00001", msg)
        self.assertIn("Mohammed", msg)
        self.assertIn("കൊണ്ടോട്ടി മണ്ഡലം യൂത്ത് ലീഗ്", msg)
        self.assertNotIn("Thank you for your contribution.", msg)
        self.assertIn("നന്ദി", msg)

    def test_link_targets_recipient_whatsapp_number(self):
        url = col.whatsapp_link(self.c, "en")
        self.assertTrue(url.startswith("https://wa.me/919876543210?text="))
        text = unquote(urlparse(url).query[len("text="):])
        self.assertIn("Coupon Serial Number: 00001", text)
        self.assertNotIn("+", url.split("?")[0])

    def test_done_page_has_share_button_and_both_languages(self):
        self.login(self.u1a)
        import uuid
        key = uuid.uuid4()
        self.client.post(reverse("collection:create"), {**FORM, "name": "Zed", "submission_key": str(key)})
        r = self.client.get(reverse("collection:done", args=[key]))
        self.assertContains(r, "Share Receipt on WhatsApp")
        self.assertContains(r, "https://wa.me/919876543210?text=")
        self.assertContains(r, "മലയാളം")

    def test_done_page_for_someone_elses_key_is_not_shown(self):
        import uuid
        key = uuid.uuid4()
        self.entry(self.u1b, key=key)
        self.login(self.u1a)
        r = self.client.get(reverse("collection:done", args=[key]))
        self.assertEqual(r.status_code, 302)

    def test_language_follows_user_selection(self):
        self.login(self.u1a)
        self.client.post(reverse("core:set_language"), {"language": "ml", "next": "/"})
        r = self.client.get(reverse("collection:detail", args=[self.c.pk]))
        self.assertContains(r, "text=%E0%B4%95")  # url-encoded Malayalam (primary link)

    def test_amount_with_decimals(self):
        SiteSettings.objects.update(ticket_price=Decimal("99.50"))
        c = self.entry(self.u1a, "D")[0][0]
        self.assertIn("Amount Received: ₹99.50", col.build_receipt_message(c, "en"))

    def test_custom_whatsapp_receipt_template(self):
        site = SiteSettings.load()
        site.whatsapp_receipt_template = "Receipt #{serial} for {recipient}: Amount ₹{amount} received on {date} at {panchayat} - {unit}."
        site.whatsapp_receipt_template_ml = "കൂപ്പൺ #{serial} - {recipient}: തുക ₹{amount} ({date}, {unit})."
        site.save()

        msg_en = col.build_receipt_message(self.c, "en")
        self.assertEqual(
            msg_en,
            f"Receipt #00001 for Mohammed: Amount ₹100 received on {self.c.collected_on.strftime('%d-%m-%Y')} at {self.u1a.panchayat.name} - {self.u1a.unit_name}."
        )

        msg_ml = col.build_receipt_message(self.c, "ml")
        self.assertEqual(
            msg_ml,
            f"കൂപ്പൺ #00001 - Mohammed: തുക ₹100 ({self.c.collected_on.strftime('%d-%m-%Y')}, {self.u1a.unit_name})."
        )


class CombinedReceiptTests(BaseCase):
    def test_multiple_coupons_produce_single_combined_receipt(self):
        self.login(self.u1a)
        key = uuid.uuid4()
        cols, _ = self.entry(
            self.u1a,
            recipient_data={"name": "Multi Buyer", "phone": "+919876543210", "whatsapp": "+919876543210"},
            quantity=3,
            key=key,
        )
        recipient = cols[0].recipient
        r = self.client.get(reverse("collection:done", args=[key]))
        self.assertEqual(r.status_code, 200)
        # Only one Share Receipt on WhatsApp button, not 3 separate receipts
        self.assertEqual(r.content.decode("utf-8").count("Share Receipt on WhatsApp"), 1)
        self.assertContains(r, "₹300")
        for c in cols:
            self.assertContains(r, f"{c.ticket_id:05d}")

        wa_url = r.context["whatsapp_url"]
        text = unquote(urlparse(wa_url).query[len("text="):])
        self.assertIn("Total Coupons: 3", text)
        self.assertIn("Amount Received: ₹300", text)
        for c in cols:
            self.assertIn(f"{c.ticket_id:05d}", text)

        # Recipient detail page also offers the single combined receipt
        rd = self.client.get(reverse("collection:recipient_detail", args=[recipient.pk]))
        self.assertEqual(rd.status_code, 200)
        self.assertContains(rd, "Share Receipt on WhatsApp")
        self.assertContains(rd, "₹300")

        # Custom template uses combined serials and total amount
        site = SiteSettings.load()
        site.whatsapp_receipt_template = "Coupons {serial} for {recipient}: ₹{amount}"
        site.save()
        custom_msg = col.build_combined_receipt_message(cols, "en")
        serials = ", ".join(f"{c.ticket_id:05d}" for c in cols)
        self.assertEqual(custom_msg, f"Coupons {serials} for Multi Buyer: ₹300")
