from decimal import Decimal

from django.urls import reverse

from collection import services as col
from tickets import status_services

from .helpers import BaseCase


class TicketStatusTests(BaseCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        # u1a collects 3 coupons (2 for Alice, 1 for Bob); u1b collects 1 (Carol); u3 collects 4 (Dave)
        cls.entry(cls.u1a, "Alice", quantity=2)
        cls.entry(cls.u1a, "Bob", quantity=1)
        cls.entry(cls.u1b, "Carol", quantity=1)
        cls.entry(cls.u3, "Dave", quantity=4)
        # u1a submits ₹200 and admin1 approves it -> P1 collected ₹400, submitted ₹200, pending ₹200
        sub, _created = col.request_submission(cls.u1a, amount=Decimal("200.00"))
        col.decide_submission(cls.admin1, sub.pk, approve=True)

    def test_permissions_and_global_visibility(self):
        # Super Admin and Admin have global visibility across all panchayats
        for user in (self.super, self.admin1, self.admin2):
            self.login(user)
            r = self.client.get(reverse("tickets:status"))
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, "Kondotty")
            self.assertContains(r, "Pulikkal")
            self.assertContains(r, "Vazhayoor")
            # Can drill into any panchayat, even across admin branches
            r2 = self.client.get(reverse("tickets:status_panchayat", args=[self.p3.pk]))
            self.assertEqual(r2.status_code, 200)
            self.assertContains(r2, "Vazhayoor")
            self.assertContains(r2, "Pc3")
            self.assertContains(r2, "U3")

        # Area Coordinator is scoped to their own panchayat
        self.login(self.pc1a)
        r = self.client.get(reverse("tickets:status"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Kondotty")
        self.assertContains(r, "Pc1A")
        self.assertContains(r, "U1A")
        self.assertEqual(self.client.get(reverse("tickets:status_panchayat", args=[self.p2.pk])).status_code, 404)

        # Unit Coordinator is forbidden
        self.login(self.u1a)
        self.assertEqual(self.client.get(reverse("tickets:status")).status_code, 403)
        self.assertEqual(self.client.get(reverse("tickets:status_panchayat", args=[self.p1.pk])).status_code, 403)

    def test_panchayat_summary_and_coordinator_breakdown(self):
        # P1 (Kondotty): pc1a (60 books: 1..60, gave 1,2 to u1a) + pc1b (60 books: 61..120, gave 61,62 to u1b)
        detail = status_services.panchayat_status_detail(self.admin1, self.p1)
        s = detail["summary"]
        self.assertEqual(s["area_coordinator_count"], 2)
        self.assertEqual(s["unit_coordinator_count"], 2)
        self.assertEqual(s["ward_count"], 2)
        self.assertEqual(s["books_allocated"], 120)
        self.assertEqual(s["coupons_allocated"], 6000)
        self.assertEqual(s["coupons_distributed"], 4)
        self.assertEqual(s["coupons_remaining"], 5996)
        self.assertEqual(s["amount_collected"], Decimal("400.00"))
        self.assertEqual(s["amount_submitted"], Decimal("200.00"))
        self.assertEqual(s["amount_pending"], Decimal("200.00"))

        ward_names = [w.name for w in detail["wards"]]
        self.assertEqual(ward_names, ["Unit 1A", "Unit 1B"])

        ac_by_name = {r["obj"].username: r for r in detail["area_coordinators"]}
        self.assertEqual(ac_by_name["pc1a"]["books_count"], 60)
        self.assertEqual(ac_by_name["pc1a"]["coupons_assigned_down"], 100)
        self.assertEqual(ac_by_name["pc1a"]["coupons_unassigned"], 2900)
        self.assertEqual(ac_by_name["pc1a"]["coupons_distributed"], 3)
        self.assertEqual(ac_by_name["pc1a"]["amount_collected"], Decimal("300.00"))

        uc_by_name = {r["obj"].username: r for r in detail["unit_coordinators"]}
        self.assertEqual(uc_by_name["u1a"]["books_count"], 2)
        self.assertEqual(uc_by_name["u1a"]["coupons_allocated"], 100)
        self.assertEqual(uc_by_name["u1a"]["coupons_submitted"], 3)
        self.assertEqual(uc_by_name["u1a"]["coupons_remaining"], 97)
        self.assertEqual(uc_by_name["u1a"]["amount_collected"], Decimal("300.00"))

        # Filtering by ward/unit narrows Unit Coordinators list
        filtered = status_services.panchayat_status_detail(self.admin1, self.p1, unit_id=self.u1b.unit_id)
        self.assertEqual([r["obj"].username for r in filtered["unit_coordinators"]], ["u1b"])

    def test_top_recipients_on_all_dashboards(self):
        # Admin / Super Admin see Dave (4 coupons) ranked #1 globally
        for user in (self.super, self.admin1):
            self.login(user)
            r = self.client.get(reverse("dashboard:home"))
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, "Top Recipients")
            self.assertEqual(r.context["top_recipients"][0]["obj"].name, "Dave")
            self.assertEqual(r.context["top_recipients"][0]["distributed"], 4)

        # Area Coordinator and Unit Coordinator see Alice (2 coupons) ranked #1 in their scope
        for user in (self.pc1a, self.u1a):
            self.login(user)
            r = self.client.get(reverse("dashboard:home"))
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, "Top Recipients")
            self.assertEqual(r.context["top_recipients"][0]["obj"].name, "Alice")
            self.assertEqual(r.context["top_recipients"][0]["distributed"], 2)
